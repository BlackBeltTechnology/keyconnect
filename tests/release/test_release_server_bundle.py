"""Server release artifacts (release-deployment "Server release artifacts"; modular-server-deployment D12, 10.1):
`.github/scripts/server_bundle.py` builds keyconnect-server-<v>.tar.gz holding the deployment engine, the examples
and the stubs; no compose file or proxy config outside docs/deploy/examples/; every image of single-host in
images.lock; `deploy.sh` from the extracted bundle runs (no setup -> usage, exit 2), its single-host example plans
with this release's version via `migrate`, and the old entry points print the new commands and exit 1. The real
deployment of the bundle is the offline smoke in the release workflow's amd64 `server-images` leg."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".github/scripts"))
import server_bundle  # noqa: E402

V = "0.9.0"
REG = "ghcr.io/acme"
DIGESTS = {n: "sha256:" + hashlib.sha256(n.encode()).hexdigest() for n in ("api", "litellm", "keycloak", "backup")}


def python() -> str:
    found = shutil.which("python3.13") or shutil.which("python3.12") or shutil.which("python3.11")
    return (
        found
        or subprocess.run(["uv", "python", "find", ">=3.11"], capture_output=True, text=True, check=True).stdout.strip()
    )


@pytest.fixture(scope="module")
def tarball(tmp_path_factory) -> Path:
    return server_bundle.bundle(V, REG, "acme/keyconnect", DIGESTS, tmp_path_factory.mktemp("dist"))


@pytest.fixture(scope="module")
def extracted(tarball, tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("opt")
    with tarfile.open(tarball) as t:
        t.extractall(d, filter="data")
    return d / f"keyconnect-server-{V}"


def members(tarball: Path) -> dict[str, tarfile.TarInfo]:
    with tarfile.open(tarball) as t:
        return {m.name.split("/", 1)[1]: m for m in t.getmembers() if m.isfile()}


def read(tarball: Path, name: str) -> str:
    with tarfile.open(tarball) as t:
        f = t.extractfile(f"keyconnect-server-{V}/{name}")
        assert f is not None
        return f.read().decode()


def test_bundle_holds_the_engine_examples_and_stubs_and_nothing_else(tarball):
    assert tarball.name == f"keyconnect-server-{V}.tar.gz"
    assert server_bundle.check(tarball, V) == []
    m = members(tarball)
    for name in (
        "deploy.sh",
        "deploy/kcdeploy/cli.py",
        "deploy/kcdeploy/verify/checks.py",
        "deploy/module.schema.json",
        "deploy/restore_stack.py",
        "docs/deploy/examples/README.md",
        "docs/deploy/examples/single-host/setup.toml",
        "docs/deploy/examples/_shared/caddy/keyconnect.caddy",
        "docs/deploy/examples/_shared/modules/postgres/init-databases.sh",
        "docs/deploy/examples/_shared/modules/realm-sync/realm/keyconnect-realm.json",
        "restore-check.sh",
        "install.sh",
        "upgrade.sh",
        "release.env",
        "images.lock",
        "docs/deploy.md",
        "LICENSE",
    ):
        assert name in m, name
    for name in (
        "deploy.sh",
        "restore-check.sh",
        "install.sh",
        "upgrade.sh",
        "docs/deploy/examples/_shared/lib/compose-hook",
    ):
        assert m[name].mode & 0o111, name
    assert not m["deploy/module.schema.json"].mode & 0o111
    assert not any(n.endswith((".pyc", "/.env", "AGENTS.md")) or "__pycache__" in n for n in m)


def test_no_compose_file_or_proxy_config_outside_the_examples(tarball):
    for name in members(tarball):
        base = name.rsplit("/", 1)[-1]
        if (
            (base.startswith("compose") and base.endswith((".yaml", ".yml")))
            or base in ("Caddyfile", "nginx.conf")
            or base.endswith(".caddy")
        ):
            assert name.startswith("docs/deploy/examples/"), name


def test_check_reports_a_missing_and_an_extra_file(tarball, tmp_path):
    bad = tmp_path / f"keyconnect-server-{V}.tar.gz"
    with tarfile.open(tarball) as src, tarfile.open(bad, "w:gz") as dst:
        for m in src.getmembers():
            if m.name.endswith("/install.sh"):
                continue
            dst.addfile(m, src.extractfile(m))
        extra = tarfile.TarInfo(f"keyconnect-server-{V}/stray.txt")
        dst.addfile(extra, None)
    found = server_bundle.check(bad, V)
    assert any(f.startswith("missing:") and f.endswith("install.sh") for f in found)
    assert any(f.startswith("unexpected:") and f.endswith("stray.txt") for f in found)


def test_images_lock_pins_every_single_host_image(tarball):
    lock = read(tarball, "images.lock").split()
    for n in ("api", "litellm", "keycloak", "backup"):
        assert f"{REG}/keyconnect-{n}:{V}@{DIGESTS[n]}" in lock
    assert f"{REG}/keyconnect-installers:{V}" in lock
    third = [r for r in lock if "/keyconnect-" not in r]
    assert third and all("@sha256:" in r for r in third)
    assert {r.split(":")[0].rsplit("/", 1)[-1] for r in third} >= {"postgres", "redis", "caddy", "keycloak-config-cli"}
    assert not any(r.startswith(("traefik", "nginx", "haproxy")) for r in third)  # single-host only


def test_release_env_names_this_release(tarball):
    env = read(tarball, "release.env")
    assert f"KEYCONNECT_VERSION='{V}'" in env and f"KEYCONNECT_REGISTRY='{REG}'" in env
    assert "release\\.yml@refs/tags/v" in env


def test_deploy_sh_without_a_setup_exits_non_zero(extracted):
    r = subprocess.run([str(extracted / "deploy.sh")], capture_output=True, text=True, check=False,
                       env={**os.environ, "KEYCONNECT_PYTHON": python()})  # fmt: skip
    assert r.returncode == 2 and "usage: deploy.sh" in r.stderr


def test_migrate_from_the_bundle_plans_this_release(extracted, tmp_path):
    old = tmp_path / "keyconnect-0.8.0"
    old.mkdir()
    secrets = (ROOT / "docs/deploy/examples/single-host/.env.example").read_text().replace("CHANGE-ME", "x")
    (old / ".env").write_text("COMPOSE_FILE=compose.yaml:compose.prod.yaml\nKEYCONNECT_VERSION=0.8.0\n"
                              "KEYCONNECT_DOMAIN=kc.example.org\nKEYCLOAK_SMTP_HOST=smtp.example.org\n"
                              "KEYCLOAK_SMTP_FROM=keyconnect@example.org\n" + secrets)  # fmt: skip
    env = {**os.environ, "KEYCONNECT_PYTHON": python()}
    r = subprocess.run([str(extracted / "deploy.sh"), "migrate", str(old / ".env"), str(tmp_path / "setup")],
                       capture_output=True, text=True, check=False, env=env)  # fmt: skip
    assert r.returncode == 0, r.stderr
    setup = tmp_path / "setup/single-host/setup.toml"
    assert f'KEYCONNECT_VERSION = "{V}"' in setup.read_text()
    r = subprocess.run([str(extracted / "deploy.sh"), "plan", str(setup)], capture_output=True, text=True,
                       check=False, env=env)  # fmt: skip
    assert r.returncode == 0, r.stderr
    assert "443 (edge-caddy)" in r.stdout


@pytest.mark.parametrize("stub", ["install.sh", "upgrade.sh"])
def test_old_entry_points_print_the_new_commands_and_change_nothing(extracted, stub):
    r = subprocess.run([str(extracted / stub), "up"], capture_output=True, text=True, check=False)
    assert r.returncode == 1
    for cmd in ("deploy.sh migrate", "deploy.sh plan", "deploy.sh upgrade"):
        assert cmd in r.stderr


def test_digests_file_is_the_release_workflow_shape(tmp_path):
    """The release workflow writes the digests JSON with one key per KeyConnect image except the installers."""
    f = tmp_path / "d.json"
    f.write_text(json.dumps(DIGESTS))
    argv = [
        sys.executable,
        str(ROOT / ".github/scripts/server_bundle.py"),
        "bundle",
        V,
        REG,
        "acme/kc",
        str(f),
        str(tmp_path),
    ]
    out = subprocess.run(argv, check=True, capture_output=True, text=True)
    tb = Path(out.stdout.strip())
    assert tb.is_file() and server_bundle.check(tb, V) == []
