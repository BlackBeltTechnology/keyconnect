"""Group 4: hook runner (4.1), up (4.2), down/status/backup (4.3), upgrade (4.4)."""

import json
import pathlib
import secrets
import socket

import pytest
from deploytest import module_toml

from kcdeploy import hooks, lifecycle, resolve
from kcdeploy.errors import DeployError

ALL_HOOKS = ("preflight", "up", "down", "status", "logs", "backup")


PG_PASSWORD = secrets.token_hex(12)  # generated per run: no literal secret in the repo


def hooks_toml(names: tuple[str, ...]) -> str:
    return "[hooks]\n" + "".join(f'{h} = "hooks/{h}"\n' for h in names) + "\n"


@pytest.fixture
def stack(tmp_path, make_setup, recording):
    """db -> api -> edge, every hook recording; returns (setup path, set_hook(module, hook, body), calls)."""
    hook, calls = recording
    secret = "[settings.PG_PASSWORD]\nrequired = true\nsecret = true\n"
    p = make_setup(
        {
            "db": module_toml(
                "db", {"db.url": "postgresql://kc:${PG_PASSWORD}@db/kc"}, extra=secret + hooks_toml(ALL_HOOKS)
            ),
            "api": module_toml("api", {"api.url": "http://api"}, requires=("db.url",), extra=hooks_toml(ALL_HOOKS)),
            "edge": module_toml("edge", {"route-contract": "edge"}, requires=("api.url",), extra=hooks_toml(ALL_HOOKS)),
        },
        env=f"PG_PASSWORD={PG_PASSWORD}\n",
    )

    def set_hook(module: str, name: str, body: str) -> None:
        f = tmp_path / "modules" / module / "hooks" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(hook(body))
        f.chmod(0o755)

    for m in ("db", "api", "edge"):
        for h in ALL_HOOKS:
            set_hook(m, h, 'echo \'{"healthy": true, "detail": "ok"}\'' if h == "status" else "exit 0")
    return p, set_hook, calls


def verified(calls_box: list[str]):
    def verify(plan: resolve.Plan) -> None:
        calls_box.append("verify")

    return verify


# ---- 4.1 hook runner


def test_hook_gets_argv_literally_in_its_dir_with_secrets_only_in_env(stack):
    p, set_hook, calls = stack
    set_hook("db", "logs", 'pwd; echo "$PG_PASSWORD" "$KC_DEPLOY_MODULE_DIR"')
    plan = resolve.plan(p)
    r = plan.modules[0]
    res = hooks.run(plan, r, "logs", args=("2026-01-01T00:00:00Z", "a b; rm -rf /"), capture=True)
    out = res.stdout.splitlines()
    assert out[0] == str(r.module.dir)
    assert out[1] == f"{PG_PASSWORD} {r.module.dir}"
    assert calls() == ["db logs 2026-01-01T00:00:00Z a b; rm -rf /"]  # one argv entry, no shell
    assert PG_PASSWORD not in calls()[0]


@pytest.mark.parametrize(
    ("body", "healthy", "detail"),
    [
        ('echo \'{"healthy": true, "detail": "3/3 up"}\'', True, "3/3 up"),
        ('echo \'{"healthy": false, "detail": "starting"}\'', False, "starting"),
        ("echo not-json", False, "status hook printed no JSON: not-json"),
        ("exit 3", False, "status hook exit 3"),
    ],
)
def test_status_json(stack, body, healthy, detail):
    p, set_hook, _ = stack
    set_hook("api", "status", body)
    plan = resolve.plan(p)
    assert lifecycle.status_of(plan, plan.modules[1]) == (healthy, detail)


def test_logs_since(stack):
    p, set_hook, _ = stack
    set_hook("edge", "logs", 'echo "line since $1"')
    plan = resolve.plan(p)
    assert lifecycle.logs_since(plan, plan.modules[2], "2026-12-07T10:00:00Z") == "line since 2026-12-07T10:00:00Z\n"


# ---- 4.2 up


def test_up_order_health_then_verify(stack):
    p, _, calls = stack
    box: list[str] = []
    lifecycle.up(resolve.plan(p), verify=verified(box), interval=0)
    log = calls()
    assert [c for c in log if " preflight" in c] == ["db preflight ", "api preflight ", "edge preflight "]
    assert [c for c in log if " up" in c] == ["db up ", "api up ", "edge up "]
    assert max(i for i, c in enumerate(log) if "preflight" in c) < min(i for i, c in enumerate(log) if " up" in c)
    assert box == ["verify"]


def test_preflight_failure_stops_before_any_up_and_masks(stack):
    p, set_hook, calls = stack
    set_hook(
        "api",
        "preflight",
        'echo "cannot reach postgresql://kc:$PG_PASSWORD@db.corp (KEYCONNECT_DATABASE_URL)" >&2; exit 1',
    )
    with pytest.raises(DeployError) as e:
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0)
    msg = str(e.value)
    assert "api" in msg and "preflight" in msg and "KEYCONNECT_DATABASE_URL" in msg and PG_PASSWORD not in msg
    assert not [c for c in calls() if " up" in c]


def test_published_port_taken(tmp_path, make_setup):
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    port = busy.getsockname()[1]
    toml = module_toml("edge", {"route-contract": "e"}).replace(
        "[module]\n", '[module]\npublishes = ["127.0.0.1:${EDGE_PORT}"]\n'
    )
    p = make_setup({"edge": toml + f'[settings.EDGE_PORT]\ndefault = "{port}"\n' + hooks_toml(("up",))}, hooks=("up",))
    try:
        with pytest.raises(DeployError, match=rf"edge.*127\.0\.0\.1:{port}.*EDGE_PORT"):
            lifecycle.up(resolve.plan(p), verify=verified([]), interval=0)
    finally:
        busy.close()


def test_running_module_keeps_its_own_port(tmp_path, make_setup, recording):
    """An upgrade of a running stack: the port is taken by the module itself (status healthy) -> no error."""
    hook, _ = recording
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    port = busy.getsockname()[1]
    toml = module_toml("edge", {"route-contract": "e"}).replace(
        "[module]\n", f'[module]\npublishes = ["127.0.0.1:{port}"]\n'
    )
    p = make_setup({"edge": toml + hooks_toml(("up", "status"))}, hooks=("up", "status"))
    for h in ("up", "status"):
        f = tmp_path / "modules" / "edge" / "hooks" / h
        f.write_text(hook('echo \'{"healthy": true, "detail": "running"}\''))
    try:
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0)
    finally:
        busy.close()


def test_up_hook_failure_names_the_module(stack):
    p, set_hook, calls = stack
    set_hook("api", "up", "exit 4")
    with pytest.raises(DeployError, match=r"module api: up failed \(exit 4\)"):
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0)
    assert "edge up " not in calls()


def test_health_wait_times_out_naming_the_module(stack):
    p, set_hook, _ = stack
    set_hook("api", "status", 'echo \'{"healthy": false, "detail": "migrations running"}\'')
    with pytest.raises(DeployError, match=r"api.*migrations running"):
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0, timeout=0)


LOGS = """cat <<'END'
api-1  | INFO: service identity started
api-1  | ERROR:keyconnect.services:/etc/keyconnect/seed.yaml is not valid, so nothing was set up:
api-1  |   groups[0].rules.defaultLimit: must be 0 to 100
api-1  | INFO: Started server process [1]
END"""


@pytest.mark.parametrize("failing", ["up", "status"])
def test_an_unhealthy_module_shows_its_last_error_lines(stack, failing):
    p, set_hook, _ = stack
    set_hook("api", "logs", LOGS)
    set_hook("api", failing, "exit 1" if failing == "up" else 'echo \'{"healthy": false, "detail": "unhealthy"}\'')
    with pytest.raises(DeployError) as e:
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0, timeout=0)
    msg = str(e.value)
    assert "last log lines of api:" in msg and "seed.yaml is not valid" in msg
    assert "groups[0].rules.defaultLimit: must be 0 to 100" in msg


# ---- 4.3 down, status, backup


def test_down_runs_in_reverse(stack):
    p, _, calls = stack
    lifecycle.down(resolve.plan(p))
    assert calls() == ["edge down ", "api down ", "db down "]


def test_status_reports_every_module(stack):
    p, set_hook, _ = stack
    set_hook("api", "status", 'echo \'{"healthy": false, "detail": "restarting"}\'')
    rows = lifecycle.status(resolve.plan(p))
    assert rows == [("db", True, "ok"), ("api", False, "restarting"), ("edge", True, "ok")]


def test_backup_runs_backup_hooks(stack):
    p, _, calls = stack
    assert lifecycle.backup(resolve.plan(p)) == 3
    assert calls() == ["db backup ", "api backup ", "edge backup "]


# ---- 4.4 upgrade


@pytest.fixture
def signed(tmp_path, monkeypatch, stack):
    """The api module gets a signed image; KEYCONNECT_COSIGN is a fake cosign (logs, exits $FAKE_COSIGN_EXIT)."""
    p, set_hook, calls = stack
    mt = tmp_path / "modules" / "api" / "module.toml"
    mt.write_text(
        mt.read_text().replace(
            "[module]\n", '[module]\nsigned_images = ["reg.example/keyconnect-api:${KEYCONNECT_VERSION}"]\n'
        )
    )
    with open(p, "a") as f:
        f.write('\n[settings]\nKEYCONNECT_VERSION = "0.9.1"\n')
    fake = tmp_path / "cosign"
    fake.write_text('#!/bin/sh\necho "cosign $*" >> "$KC_TEST_LOG"\nexit ${FAKE_COSIGN_EXIT:-0}\n')
    fake.chmod(0o755)
    monkeypatch.setenv("KEYCONNECT_COSIGN", str(fake))
    monkeypatch.setenv("KEYCONNECT_COSIGN_IDENTITY", "^https://github.com/keyconnect/")
    return p, set_hook, calls


def test_upgrade_verifies_then_backs_up_then_starts(signed):
    p, _, calls = signed
    box: list[str] = []
    lifecycle.upgrade(resolve.plan(p), verify=verified(box), interval=0)
    log = calls()
    first_backup = next(i for i, c in enumerate(log) if c.endswith("backup "))
    assert log[0].startswith("cosign verify") and "reg.example/keyconnect-api:0.9.1" in log[0]
    assert first_backup < next(i for i, c in enumerate(log) if c.endswith(" up "))
    assert box == ["verify"]


def test_unsigned_image_changes_nothing(signed, monkeypatch):
    p, _, calls = signed
    monkeypatch.setenv("FAKE_COSIGN_EXIT", "1")
    with pytest.raises(DeployError, match=r"reg\.example/keyconnect-api:0\.9\.1"):
        lifecycle.upgrade(resolve.plan(p), verify=verified([]), interval=0)
    assert [c for c in calls() if not c.startswith("cosign")] == []


def test_failed_backup_changes_nothing(signed):
    p, set_hook, calls = signed
    set_hook("db", "backup", "exit 1")
    with pytest.raises(DeployError, match=r"db.*backup"):
        lifecycle.upgrade(resolve.plan(p), verify=verified([]), interval=0)
    assert not [c for c in calls() if c.endswith(" up ")]


def test_cosign_key_verifies_against_a_key_instead_of_the_identity(signed, monkeypatch, tmp_path):
    """KEYCONNECT_COSIGN_KEY=<public key file> (relative to the setup): `cosign verify --key`, no keyless identity
    (a registry mirror re-signing with its own key)."""
    p, _, calls = signed
    (tmp_path / "cosign.pub").write_text("pub")
    monkeypatch.setenv("KEYCONNECT_COSIGN_KEY", "cosign.pub")
    lifecycle.verify_signatures(resolve.plan(p))
    verify = [c for c in calls() if c.startswith("cosign")]
    assert verify and all(f"--key {tmp_path / 'cosign.pub'}" in c and "--certificate-identity" not in c for c in verify)


def test_up_verifies_signatures_before_any_module_starts(signed, monkeypatch):
    """release-deployment "Signed images": `up` (a first install too) verifies every signed image before starting
    anything; an unsigned image starts nothing."""
    p, _, calls = signed
    monkeypatch.setenv("FAKE_COSIGN_EXIT", "1")
    with pytest.raises(DeployError, match="does not verify"):
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0)
    assert [c for c in calls() if not c.startswith("cosign")] == [c for c in calls() if c.split()[1] == "preflight"]


def test_upgrade_without_backup_module_needs_confirmation(tmp_path, make_setup, recording):
    hook, calls = recording
    p = make_setup({"a": module_toml("a", extra=hooks_toml(("up",)))}, hooks=("up",))
    (tmp_path / "modules" / "a" / "hooks" / "up").write_text(hook())
    with pytest.raises(DeployError, match="--no-backup"):
        lifecycle.upgrade(resolve.plan(p), verify=verified([]), interval=0)
    assert calls() == []
    lifecycle.upgrade(resolve.plan(p), verify=verified([]), interval=0, allow_no_backup=True)
    assert calls() == ["a up "]


def test_status_json_is_parsed_not_evaluated(stack):
    p, set_hook, _ = stack
    set_hook("db", "status", "echo '" + json.dumps({"healthy": "yes", "detail": 1}) + "'")
    plan = resolve.plan(p)
    assert lifecycle.status_of(plan, plan.modules[0]) == (False, "status hook printed invalid JSON fields")


def test_signed_images_in_schema():
    schema = json.loads((pathlib.Path(lifecycle.__file__).resolve().parents[1] / "module.schema.json").read_text())
    assert "signed_images" in schema["properties"]["module"]["properties"]


# ---- local builds (KEYCONNECT_LOCAL_IMAGES)


@pytest.fixture
def local_signed(signed, monkeypatch):
    """`signed` plus a second, local image (keyconnect-local/...) and a fake `docker image inspect`."""
    p, _, calls = signed
    mt = p.parent / "modules" / "api" / "module.toml"
    mt.write_text(
        mt.read_text().replace(
            'signed_images = ["reg.example/keyconnect-api:${KEYCONNECT_VERSION}"]',
            'signed_images = ["reg.example/keyconnect-api:${KEYCONNECT_VERSION}", '
            '"keyconnect-local/keyconnect-litellm:${KEYCONNECT_VERSION}"]',
        )
    )
    present: set[str] = {"keyconnect-local/keyconnect-litellm:0.9.1"}
    monkeypatch.setattr(lifecycle, "_image_present", lambda image: image in present)
    return p, calls, present


def test_local_images_skip_only_their_prefix(local_signed, monkeypatch):
    """KEYCONNECT_LOCAL_IMAGES=keyconnect-local: images under that prefix are local builds (no cosign); every other
    signed image is still verified."""
    p, calls, _ = local_signed
    monkeypatch.setenv("KEYCONNECT_LOCAL_IMAGES", "keyconnect-local")
    lifecycle.verify_signatures(resolve.plan(p))
    verified_images = [c.split()[-1] for c in calls() if c.startswith("cosign")]
    assert verified_images == ["reg.example/keyconnect-api:0.9.1"]


def test_without_local_images_a_local_build_is_refused(local_signed, monkeypatch):
    """Without the setting a local build is just an unsigned image; the error names the setting to set."""
    p, _, _ = local_signed
    fake = p.parent / "cosign"
    fake.write_text('#!/bin/sh\ncase "$*" in *keyconnect-local/*) exit 1;; esac\nexit 0\n')
    with pytest.raises(
        DeployError,
        match=r"keyconnect-local/keyconnect-litellm:0\.9\.1 does not verify.*KEYCONNECT_LOCAL_IMAGES=keyconnect-local",
    ):
        lifecycle.verify_signatures(resolve.plan(p))


@pytest.mark.parametrize("value", ["ghcr.io/keyconnect", "localhost:5000", "localhost", "reg.example", "a/b", ""])
def test_local_images_must_name_a_local_prefix(local_signed, monkeypatch, value):
    """A prefix Docker would read as a registry host (a dot, a port, localhost) or a nested path is refused: the
    setting can never turn off verification for a remote registry."""
    p, _, _ = local_signed
    monkeypatch.setenv("KEYCONNECT_LOCAL_IMAGES", value)
    if value == "":
        lifecycle.verify_signatures(resolve.plan(p))  # unset = off
        return
    with pytest.raises(DeployError, match="KEYCONNECT_LOCAL_IMAGES"):
        resolve.plan(p)


def test_local_image_missing_on_this_machine_is_refused(local_signed, monkeypatch):
    """A local name that is not built here would be pulled from Docker Hub (docker.io/keyconnect-local/...): refused
    before anything starts."""
    p, calls, present = local_signed
    present.clear()
    monkeypatch.setenv("KEYCONNECT_LOCAL_IMAGES", "keyconnect-local")
    with pytest.raises(DeployError, match=r"not on this machine.*Docker Hub"):
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0)
    assert not [c for c in calls() if c.endswith(" up ")]


def test_local_images_warn_in_the_plan(local_signed, monkeypatch):
    p, _, _ = local_signed
    monkeypatch.setenv("KEYCONNECT_LOCAL_IMAGES", "keyconnect-local")
    assert any("KEYCONNECT_LOCAL_IMAGES" in w and "not for production" in w for w in resolve.plan(p).warnings)


def test_signed_image_is_the_tag_that_runs(signed, monkeypatch):
    """KEYCONNECT_IMAGE_TAG (the tag compose runs) is the tag verified; empty = KEYCONNECT_VERSION."""
    p, _, calls = signed
    mt = p.parent / "modules" / "api" / "module.toml"
    mt.write_text(mt.read_text().replace(":${KEYCONNECT_VERSION}", ":${KEYCONNECT_IMAGE_TAG}"))
    assert resolve.plan(p).settings["KEYCONNECT_IMAGE_TAG"] == "0.9.1"
    monkeypatch.setenv("KEYCONNECT_IMAGE_TAG", "s1")
    lifecycle.verify_signatures(resolve.plan(p))
    assert [c.split()[-1] for c in calls() if c.startswith("cosign")] == ["reg.example/keyconnect-api:s1"]


def test_signed_image_switched_off_by_a_setting_is_not_checked(signed, monkeypatch):
    """A signed_images entry that renders empty (e.g. ${KEYCONNECT_INSTALLERS_IMAGE} for KEYCONNECT_INSTALLERS=none)
    is not checked: only images that run are."""
    p, _, calls = signed
    mt = p.parent / "modules" / "api" / "module.toml"
    mt.write_text(
        mt.read_text().replace('"reg.example/keyconnect-api:${KEYCONNECT_VERSION}"', '"${OPTIONAL_IMAGE}"')
        + '\n[settings.OPTIONAL_IMAGE]\ndefault = ""\n'
    )
    lifecycle.verify_signatures(resolve.plan(p))
    assert not [c for c in calls() if c.startswith("cosign")]


def test_bare_port_publish_is_checked_on_loopback(monkeypatch):
    """A bind of only a port (`80`: every address, IPv4 and IPv6, as 0.x published) is probed on 127.0.0.1."""
    seen: list[tuple] = []
    monkeypatch.setattr(
        lifecycle.socket,
        "create_connection",
        lambda addr, timeout: seen.append(addr) or (_ for _ in ()).throw(OSError()),
    )
    assert not lifecycle._listening("80") and not lifecycle._listening("[::]:443")
    assert seen == [("127.0.0.1", 80), ("127.0.0.1", 443)]


def test_single_host_publishes_on_every_address_ipv6_included():
    """The edge defaults publish `80`/`443` (all addresses, IPv6 too), not `0.0.0.0:` (IPv4 only)."""
    import tomllib

    root = pathlib.Path(__file__).resolve().parents[3] / "docs/deploy/examples/_shared/modules/edge-caddy/module.toml"
    s = tomllib.loads(root.read_text())["settings"]
    assert s["KEYCONNECT_EDGE_BIND_HTTP"]["default"] == "80" and s["KEYCONNECT_EDGE_BIND_HTTPS"]["default"] == "443"


def test_up_verifies_signatures_before_any_preflight_hook(signed, monkeypatch):
    """Security review H1: preflight hooks may run images (keycloak-external runs the api image with the Keycloak
    admin password): signatures are verified before any hook, preflight included."""
    p, set_hook, calls = signed
    set_hook("api", "preflight", "true")
    monkeypatch.setenv("FAKE_COSIGN_EXIT", "1")
    with pytest.raises(DeployError, match="does not verify"):
        lifecycle.up(resolve.plan(p), verify=verified([]), interval=0)
    assert not [c for c in calls() if not c.startswith("cosign")], calls()


@pytest.mark.parametrize("where", ["settings", "env"])
def test_keyconnect_offline_cannot_be_set_by_the_operator(signed, monkeypatch, where):
    """Security review H2: KEYCONNECT_OFFLINE is the engine's own record that a checked set was loaded; set in the
    setup, the .env or the environment it is refused (it would skip cosign for registry images)."""
    p, _, _ = signed
    if where == "settings":
        p.write_text(
            p.read_text().replace(
                'KEYCONNECT_VERSION = "0.9.1"', 'KEYCONNECT_VERSION = "0.9.1"\nKEYCONNECT_OFFLINE = "1"'
            )
        )
    else:
        monkeypatch.setenv("KEYCONNECT_OFFLINE", "1")
    with pytest.raises(DeployError, match="KEYCONNECT_OFFLINE"):
        resolve.plan(p)
