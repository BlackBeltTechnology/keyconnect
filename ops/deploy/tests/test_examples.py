"""6.2-6.5 (spec deployment-examples): every example under docs/deploy/examples resolves (`plan`) with its .env
template filled, holds only marked placeholders as secrets, and its modules' hooks are executable. Runs no hook
(`check`, which runs preflight hooks, is the CI leg)."""

import os
import pathlib
import re
import shutil

import pytest

from kcdeploy import cli, manifest, resolve

EXAMPLES = pathlib.Path(__file__).resolve().parents[3] / "docs/deploy/examples"
SETUPS = sorted(p.parent for p in EXAMPLES.glob("*/setup.toml"))


def copied(example: pathlib.Path, tmp: pathlib.Path) -> pathlib.Path:
    """The example as an operator gets it: the directory plus _shared, symlinks dereferenced, .env filled."""
    shutil.copytree(example, tmp / example.name, symlinks=False)
    shutil.copytree(EXAMPLES / "_shared", tmp / "_shared", symlinks=False)
    template = example / ".env.example"
    if template.exists():
        lines = [
            re.sub(r"CHANGE-ME\S*", "test-value", ln.split(" #")[0]).strip() for ln in template.read_text().splitlines()
        ]
        (tmp / example.name / ".env").write_text("\n".join(ln for ln in lines if ln and not ln.startswith("#")) + "\n")
    return tmp / example.name / "setup.toml"


def test_there_are_examples():
    assert {p.name for p in SETUPS} >= {
        "single-host",
        "test",
        "staging",
        "own-certs",
        "behind-traefik",
        "behind-caddy",
        "behind-load-balancer",
        "traefik-edge",
        "caddy-edge-import",
        "nginx-edge",
        "external-postgres",
        "external-redis",
        "external-keycloak",
        "all-external",
        "litellm-replicas",
        "no-backup",
    }


@pytest.mark.parametrize("example", SETUPS, ids=lambda p: p.name)
def test_example_plans(example, tmp_path, capsys):
    assert cli.main(["plan", str(copied(example, tmp_path))]) == 0, capsys.readouterr().err
    assert "published:" in capsys.readouterr().out


RELEASE_REGISTRY = "ghcr.io/blackbelttechnology"  # release.yml `prepare`: ghcr.io/<repository owner, lower case>


@pytest.mark.parametrize("example", SETUPS, ids=lambda p: p.name)
def test_example_pulls_keyconnect_images_from_the_release_registry(example, tmp_path):
    """Without KEYCONNECT_REGISTRY in the setup, every KeyConnect image comes from the registry the release publishes
    to (the first modular release defaulted to ghcr.io/keyconnect: a fresh install failed its signature check)."""
    if re.search(r"^KEYCONNECT_REGISTRY\s*=", (example / "setup.toml").read_text(), re.M):
        pytest.skip("sets its own registry (local builds)")
    images = {i for m in resolve.plan(copied(example, tmp_path)).modules for i in m.signed_images}
    assert images and all(i.startswith(RELEASE_REGISTRY + "/keyconnect-") for i in images), images


@pytest.mark.parametrize("example", SETUPS, ids=lambda p: p.name)
def test_example_holds_only_marked_placeholders(example):
    secret_names = {
        s.name
        for d in (EXAMPLES / "_shared/modules").iterdir()
        if (d / "module.toml").exists()
        for s in manifest.load(d).settings.values()
        if s.secret
    }
    files = [p for p in example.rglob("*") if p.is_file()]
    for f in files:
        for line in f.read_text().splitlines():
            m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*\"?([^\"#\s]*)", line)
            if m and m.group(1) in secret_names and m.group(2):
                assert m.group(2).startswith(("CHANGE-ME", "sk-CHANGE-ME", "k1:CHANGE-ME")), (f.name, line)


def test_shared_modules_load_and_hooks_are_executable():
    mods = [d for d in (EXAMPLES / "_shared/modules").iterdir() if (d / "module.toml").exists()]
    assert len(mods) >= 12
    for d in mods:
        m = manifest.load(d)  # raises if a hook is missing or not executable
        assert m.hooks, d.name
        if "up" in m.hooks:  # a check-only module (keycloak-external) runs nothing
            assert (d / "compose.yaml").exists(), d.name
    lib = EXAMPLES / "_shared/lib"
    assert all(os.access(lib / n, os.X_OK) for n in ("compose-hook", "derive.py", "status.py"))


def test_engine_reads_late_slots_of_the_examples():
    """keyconnect-api <-> litellm is a late reference, not a cycle (keycloak no longer calls keyconnect-api:
    keyconnect-owns-membership removed the event listener)."""
    text = (EXAMPLES / "_shared/modules/keyconnect-api/module.toml").read_text()
    assert "${late:litellm.url}" in text
    assert "${late:api.url}" not in (EXAMPLES / "_shared/modules/keycloak/module.toml").read_text()
    assert resolve.TEMPLATE.pattern.count("late:") == 1


def test_index_links_every_example_and_the_spec_lists_them():
    """8.5: the index links every example directory; the deployment-examples spec names every one."""
    index = (EXAMPLES / "README.md").read_text()
    spec = EXAMPLES.parents[2] / "openspec/specs/deployment-examples/spec.md"
    spec_text = spec.read_text() if spec.exists() else ""
    for example in SETUPS:
        linked = f"]({example.name}/)" in index or f"]({example.name}/README.md)" in index
        assert linked, f"{example.name} missing from docs/deploy/examples/README.md"
        assert f"`{example.name}`" in spec_text, f"{example.name} missing from the deployment-examples spec"
    assert "```mermaid" in index


def test_keyconnect_api_starts_after_migrate_and_never_when_it_fails(tmp_path, monkeypatch):
    """X420 (13.29) on the deploy.sh path: in every example keyconnect-api requires `db.keyconnect.migrated`, which
    only the migrate job module provides, so it starts after migrate; a failing migrate stops `up` before it."""
    from kcdeploy import lifecycle
    from kcdeploy.errors import DeployError

    for example in SETUPS:
        plan = resolve.plan(copied(example, tmp_path / example.name))
        names = [r.module.name for r in plan.modules]
        if "keyconnect-api" in names:
            assert names.index("migrate") < names.index("keyconnect-api"), example.name

    plan = resolve.plan(copied(EXAMPLES / "single-host", tmp_path / "run"))
    started: list[str] = []

    def fake_run(p, r, hook, **kw):
        import subprocess

        started.append(r.module.name)
        return subprocess.CompletedProcess([], 1 if r.module.name == "migrate" else 0, "", "")

    monkeypatch.setattr(lifecycle.hooks, "run", fake_run)
    with pytest.raises(DeployError, match="module migrate: up failed"):
        lifecycle.start(plan)
    assert "keyconnect-api" not in started and started[-1] == "migrate"


def test_litellm_starts_after_keyconnect_api_and_not_when_it_is_unhealthy(tmp_path, monkeypatch):
    """X421 (13.30) on the deploy.sh path: litellm requires `api.url` (its model cost map), so it starts after
    keyconnect-api, whose `up` waits until healthy (compose --wait); an unhealthy api stops `up` before litellm."""
    from kcdeploy import lifecycle
    from kcdeploy.errors import DeployError

    plan = resolve.plan(copied(EXAMPLES / "single-host", tmp_path))
    names = [r.module.name for r in plan.modules]
    assert names.index("keyconnect-api") < names.index("litellm")
    started: list[str] = []

    def fake_run(p, r, hook, **kw):
        import subprocess

        started.append(r.module.name)
        return subprocess.CompletedProcess([], 1 if r.module.name == "keyconnect-api" else 0, "", "")

    monkeypatch.setattr(lifecycle.hooks, "run", fake_run)
    with pytest.raises(DeployError, match="module keyconnect-api: up failed"):
        lifecycle.start(plan)
    assert "litellm" not in started


def test_every_long_running_service_has_the_production_health_timing():
    """release-deployment "Health checks and logs" (P408): every service of the shared modules that runs (not a
    job) has a health check every 10 s, 3 retries (unhealthy within 30 s); a start period may give it time to boot."""
    for d in (EXAMPLES / "_shared/modules").iterdir():
        f = d / "compose.yaml"
        if not f.exists() or "KC_JOB" in (d / "module.toml").read_text():
            continue
        text = f.read_text()
        assert "healthcheck:" in text or "keyconnect-api" in d.name, f"{d.name}: no health check"
        if "healthcheck:" not in text:  # keyconnect-api: the image's HEALTHCHECK, timing set below
            continue
        hc = text.split("healthcheck:", 1)[1]
        assert "interval: 10s" in hc and "retries: 3" in hc and "timeout: 5s" in hc, d.name


def test_compose_hook_fails_when_the_compose_config_is_invalid(tmp_path):
    """A module whose compose file cannot be read (e.g. a required variable missing) fails `up`, never reports an
    empty module as started."""
    import subprocess

    mod = tmp_path / "m"
    (mod / "hooks").mkdir(parents=True)
    (mod / "compose.yaml").write_text("services:\n  a:\n    image: busybox\n    environment:\n      X: ${NEEDED:?}\n")
    env = {
        **os.environ,
        "KEYCONNECT_COMPOSE_PROJECT": "kc-hook-test",
        "KC_DEPLOY_MODULE_DIR": str(mod),
        "KC_DEPLOY_MODULE": "m",
        "KC_DEPLOY_SETUP_DIR": str(tmp_path),
        "KC_DEPLOY_HOOK": "up",
    }
    env.pop("NEEDED", None)
    r = subprocess.run(
        [str(EXAMPLES / "_shared/lib/compose-hook")], env=env, capture_output=True, text=True, check=False
    )
    assert r.returncode != 0 and "NEEDED" in r.stderr


@pytest.mark.parametrize(
    ("state", "recreated"),
    [
        ("", False),  # first start
        ("a running healthy 4", False),
        ("a running starting 0", False),
        ("a running none 0", False),
        ("a running unhealthy 0", True),
        ("a restarting unhealthy 3", True),
        ("a running starting 3", True),
        ("a exited none 0", True),
    ],
)
def test_up_starts_a_failed_container_afresh(tmp_path, state, recreated):
    """A corrected seed.yaml works on the first `up`: a container that failed before is not judged by its old state."""
    import subprocess

    mod, bin_ = tmp_path / "m", tmp_path / "bin"
    mod.mkdir()
    bin_.mkdir()
    docker = bin_ / "docker"
    docker.write_text(
        f"""#!/bin/sh
echo "$*" >> "{tmp_path}/calls"
case "$*" in
  *"config --services"*) echo a ;;
  *"ps -aq a"*) [ -z "{state}" ] || echo id1 ;;
  inspect*) echo "{state}" ;;
esac
"""
    )
    docker.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "KEYCONNECT_COMPOSE_PROJECT": "kc-hook-failed",
        "KC_DEPLOY_MODULE_DIR": str(mod),
        "KC_DEPLOY_MODULE": "m",
        "KC_DEPLOY_SETUP_DIR": str(tmp_path),
        "KC_DEPLOY_HOOK": "up",
        "KEYCONNECT_PUBLIC_URL": "https://kc.example.org",
    }
    r = subprocess.run(
        [str(EXAMPLES / "_shared/lib/compose-hook")], env=env, capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stderr
    ups = [c for c in (tmp_path / "calls").read_text().splitlines() if " up -d " in c]
    assert [c.endswith("--force-recreate a") for c in ups] == ([True, False] if recreated else [False])
    assert "--wait" in ups[-1]


def test_offline_modules_use_the_loaded_tags_without_digest(tmp_path):
    """KEYCONNECT_OFFLINE=1: a loaded set has tags only (`docker load` records no repository digest on the classic
    store), so compose-hook points each digest-pinned image at its tag and never pulls (the set's SHA256SUMS is the
    integrity check), as 0.x's offline compose file did."""
    import subprocess

    mod = tmp_path / "m"
    (mod / "hooks").mkdir(parents=True)
    (mod / "compose.yaml").write_text(
        "services:\n  a:\n    image: postgres:18-alpine@sha256:" + "a" * 64 + "\n  b:\n    image: local/x:1\n"
    )
    env = {
        **os.environ,
        "KEYCONNECT_COMPOSE_PROJECT": "kc-hook-offline",
        "KC_DEPLOY_MODULE_DIR": str(mod),
        "KC_DEPLOY_MODULE": "m",
        "KC_DEPLOY_SETUP_DIR": str(tmp_path),
        "KC_DEPLOY_HOOK": "export",
        "KEYCONNECT_OFFLINE": "1",
        "KEYCONNECT_PUBLIC_URL": "https://kc.example.org",
    }
    out = tmp_path / "out"
    out.mkdir()
    r = subprocess.run(
        [str(EXAMPLES / "_shared/lib/compose-hook"), str(out)], env=env, capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stderr
    import json

    services = json.loads((out / "m.json").read_text())["services"]
    assert services["a"]["image"] == "postgres:18-alpine" and services["a"]["pull_policy"] == "never"
    assert services["b"]["image"] == "local/x:1"


def test_compose_exports_are_private(tmp_path):
    """Security review M5: exported compose configs hold every secret: files 0600, the directory 0700."""
    import stat
    import subprocess

    mod = tmp_path / "m"
    (mod / "hooks").mkdir(parents=True)
    (mod / "compose.yaml").write_text("services:\n  a:\n    image: busybox\n    environment:\n      PW: s3cret\n")
    env = {
        **os.environ,
        "KEYCONNECT_COMPOSE_PROJECT": "kc-hook-perm",
        "KC_DEPLOY_MODULE_DIR": str(mod),
        "KC_DEPLOY_MODULE": "m",
        "KC_DEPLOY_SETUP_DIR": str(tmp_path),
        "KC_DEPLOY_HOOK": "export",
        "KEYCONNECT_PUBLIC_URL": "https://kc.example.org",
    }
    out = tmp_path / "out"
    r = subprocess.run(
        [str(EXAMPLES / "_shared/lib/compose-hook"), str(out)], env=env, capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stderr
    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    assert stat.S_IMODE((out / "m.json").stat().st_mode) == 0o600


def test_first_admin_email_unset_warns_and_no_mail_server_is_needed(tmp_path, capsys, monkeypatch):
    """keyconnect-owns-membership 2.2 (D3, D4): `check`/`plan` warn without KEYCONNECT_FIRST_ADMIN_EMAIL (nobody can
    become the first realm admin); no example sets a mail server (group-admins-and-admin-plugin D5)."""
    setup = copied(EXAMPLES / "single-host", tmp_path)
    monkeypatch.setenv("KEYCONNECT_FIRST_ADMIN_EMAIL", "")  # set but empty overrides the setup
    assert cli.main(["plan", str(setup)]) == 0
    assert "warning: KEYCONNECT_FIRST_ADMIN_EMAIL is not set" in capsys.readouterr().out
    assert not [p.name for p in SETUPS if "SMTP" in (p / "setup.toml").read_text()]


@pytest.mark.parametrize("example", SETUPS, ids=lambda p: p.name)
def test_upgrade_from_an_env_without_the_salt_key_says_to_reuse_the_master_key(example, tmp_path, capsys, monkeypatch):
    """An install from before the KeyConnect plugin has no LITELLM_SALT_KEY in its .env. LiteLLM encrypted its
    stored credentials with the master key (its fallback salt), so `plan` refuses and says to set the salt key to
    the LITELLM_MASTER_KEY value and why, never printing the secret; a new install is told to use a random value.
    With the master key's value the plan resolves."""
    monkeypatch.delenv("LITELLM_SALT_KEY", raising=False)
    monkeypatch.delenv("LITELLM_MASTER_KEY", raising=False)
    setup = copied(example, tmp_path)
    env = setup.parent / ".env"
    lines = env.read_text().splitlines()
    if not any(ln.startswith("LITELLM_SALT_KEY=") for ln in lines):
        pytest.skip("this example's .env has no LiteLLM salt key")
    master = next(ln.split("=", 1)[1] for ln in lines if ln.startswith("LITELLM_MASTER_KEY="))
    env.write_text("\n".join(ln for ln in lines if not ln.startswith("LITELLM_SALT_KEY=")) + "\n")
    assert cli.main(["plan", str(setup)]) != 0
    err = capsys.readouterr().err
    assert "LITELLM_SALT_KEY" in err and "value of LITELLM_MASTER_KEY" in err
    assert "encrypted" in err and "random" in err  # why, and what a new install sets
    assert master not in err
    env.write_text(env.read_text() + f"LITELLM_SALT_KEY={master}\n")
    assert cli.main(["plan", str(setup)]) == 0, capsys.readouterr().err
