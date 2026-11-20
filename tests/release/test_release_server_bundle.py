"""Server release artifacts (release-deployment "Server release artifacts", "Deploy from a release"):
`.github/scripts/server_bundle.py` builds keyconnect-server-<v>.tar.gz with the expected file list and every image
pinned; `install.sh` from that bundle, with stub `docker` and `cosign` on PATH: init generates the secrets, up refuses
an unfilled .env, verifies + pulls online, checks the offline image set against SHA256SUMS before `docker load`,
and upgrade backs up first (a failed backup stops before anything changes). The real stack run is the release
workflow's `server-smoke` job."""

import hashlib
import json
import os
import platform
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".github/scripts"))
import server_bundle  # noqa: E402

V = "0.9.0"
REG = "ghcr.io/acme"
DIGESTS = {n: "sha256:" + hashlib.sha256(n.encode()).hexdigest() for n in ("api", "litellm", "keycloak", "backup")}
ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}[platform.machine().lower()]
STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$STUB_LOG"
case "$(basename "$0") $*" in
  *"$STUB_FAIL"*) exit 1 ;;
esac
[ "$1 $2" = "load -q" ] && cat > /dev/null
exit 0
"""


@pytest.fixture(scope="module")
def tarball(tmp_path_factory) -> Path:
    return server_bundle.bundle(V, REG, "acme/keyconnect", DIGESTS, tmp_path_factory.mktemp("dist"))


def members(tarball: Path) -> dict[str, tarfile.TarInfo]:
    with tarfile.open(tarball) as t:
        return {m.name.split("/", 1)[1]: m for m in t.getmembers() if m.isfile()}


def read(tarball: Path, name: str) -> str:
    with tarfile.open(tarball) as t:
        f = t.extractfile(f"keyconnect-server-{V}/{name}")
        assert f is not None
        return f.read().decode()


def test_bundle_lists_the_production_stack_and_nothing_else(tarball):
    assert tarball.name == f"keyconnect-server-{V}.tar.gz"
    assert server_bundle.check(tarball, V) == []
    m = members(tarball)
    for name in (
        "compose.yaml",
        "compose.prod.yaml",
        "compose.release.yaml",
        "compose.offline.yaml",
        "release.env",
        "images.lock",
        ".env.example",
        "install.sh",
        "upgrade.sh",
        "restore-check.sh",
        "caddy/Caddyfile",
        "postgres/init-databases.sh",
        "keycloak/realm/keyconnect-realm.json",
        "litellm/config.yaml",
        "backup/backup.sh",
        "docs/deploy.md",
        "LICENSE",
    ):
        assert name in m, name
    assert any(n.startswith("keycloak/theme/keyconnect/") for n in m) and any(n.startswith("brand/") for n in m)
    assert m["install.sh"].mode & 0o111 and not m["compose.yaml"].mode & 0o111
    assert not any(n == ".env" or n.endswith((".pyc", ".key")) for n in m)


def test_check_reports_a_missing_and_an_extra_file(tarball, tmp_path):
    other = tmp_path / tarball.name
    with tarfile.open(tarball) as src, tarfile.open(other, "w:gz") as dst:
        for mem in src.getmembers():
            if not mem.name.endswith("/install.sh"):
                dst.addfile(mem, src.extractfile(mem))
        extra = tarfile.TarInfo(f"keyconnect-server-{V}/.env")
        dst.addfile(extra)
    assert server_bundle.check(other, V) == [
        f"missing: keyconnect-server-{V}/install.sh",
        f"unexpected: keyconnect-server-{V}/.env",
    ]


def test_every_image_is_pinned_and_the_offline_set_uses_plain_tags(tarball):
    release = yaml.safe_load(read(tarball, "compose.release.yaml"))["services"]
    assert release["keyconnect-api"]["image"] == f"{REG}/keyconnect-api:{V}@{DIGESTS['api']}"
    assert release["migrate"]["image"] == release["keyconnect-api"]["image"]
    assert release["model-map-init"]["image"] == f"{REG}/keyconnect-litellm:{V}@{DIGESTS['litellm']}"
    assert release["installers-init"]["image"] == f"{REG}/keyconnect-installers:{V}"  # it contains the bundle
    lock = read(tarball, "images.lock").split()
    upstream = [r for r in lock if "/keyconnect-" not in r]
    assert upstream and all("@sha256:" in r for r in upstream)  # postgres, redis, caddy as pinned in compose.yaml
    assert {r.split(":")[0] for r in upstream} >= {"caddy", "redis"} and any(
        r.startswith("postgres:") for r in upstream
    )
    offline = yaml.safe_load(read(tarball, "compose.offline.yaml"))["services"]
    assert all(s["pull_policy"] == "never" and "@" not in s["image"] for s in offline.values())
    assert {s["image"] for s in offline.values()} == {r.split("@")[0] for r in lock}
    env = read(tarball, "release.env")
    assert f"KEYCONNECT_VERSION='{V}'" in env and f"KEYCONNECT_REGISTRY='{REG}'" in env
    assert r"^https://github\.com/acme/keyconnect/\.github/workflows/release\.yml@refs/tags/v" in env


# install.sh ---------------------------------------------------------------------------------------------------------


@pytest.fixture
def server(tarball, tmp_path):
    with tarfile.open(tarball) as t:
        t.extractall(tmp_path, filter="data")
    d = tmp_path / f"keyconnect-server-{V}"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("docker", "cosign"):
        (bin_dir / name).write_text(STUB)
        (bin_dir / name).chmod(0o755)
    log = tmp_path / "log"
    log.touch()

    def run(*args: str, fail: str = "never-matches") -> tuple[int, list[str], str]:
        log.write_text("")
        env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin", "STUB_LOG": str(log)}
        env["STUB_FAIL"] = fail
        for k in ("KEYCONNECT_REGISTRY", "KEYCONNECT_COSIGN_KEY", "KEYCONNECT_COSIGN_IDENTITY"):
            env.pop(k, None)
        p = subprocess.run(["sh", str(d / "install.sh"), *args], check=False, env=env, capture_output=True, text=True)
        return p.returncode, log.read_text().splitlines(), p.stdout + p.stderr

    return d, run


def env_of(d: Path) -> dict[str, str]:
    lines = [x for x in (d / ".env").read_text().splitlines() if x and not x.startswith("#")]
    return dict(x.split("=", 1) for x in lines)


def fill(d: Path) -> None:
    text = (d / ".env").read_text().replace("age1CHANGEME", "age1qyqszqgpqyqszqgpqyqszqgpqyqszqgp")
    (d / ".env").write_text(text)


def test_init_generates_every_secret_and_up_refuses_an_unfilled_env(server):
    d, run = server
    code, _, out = run("up")
    assert code != 0 and "./install.sh init" in out
    code, log, _ = run("init", "kc.example.org")
    assert code == 0 and log == []  # no docker call
    e = env_of(d)
    assert (d / ".env").stat().st_mode & 0o077 == 0
    assert e["KEYCONNECT_DOMAIN"] == "kc.example.org" and e["KEYCONNECT_VERSION"] == V
    assert (
        e["KEYCONNECT_REGISTRY"] == REG and e["COMPOSE_FILE"] == "compose.yaml:compose.prod.yaml:compose.release.yaml"
    )
    secrets = {k: v for k, v in e.items() if k.startswith(("PG_PASSWORD", "KEYCLOAK_", "KEYCONNECT_SESSION"))}
    assert secrets and all(len(v) == 48 and "CHANGE" not in v for v in secrets.values())
    assert e["LITELLM_MASTER_KEY"].startswith("sk-") and e["KEYCONNECT_ENCRYPTION_KEY"].startswith("k1:")
    assert len(set(secrets.values())) == len(secrets)
    code, log, out = run("up")
    assert code != 0 and "BACKUP_AGE_RECIPIENT" in out and log == []
    assert run("init")[0] != 0  # never overwrites .env


def test_up_online_verifies_signatures_then_pulls_and_starts(server):
    d, run = server
    run("init")
    fill(d)
    code, log, out = run("up")
    assert code == 0, out
    verified = [x for x in log if x.startswith("cosign verify")]
    assert len(verified) == 5 and all(f"{REG}/keyconnect-" in x and f":{V}" in x for x in verified)
    assert log[-2:] == ["docker compose pull --quiet", "docker compose up -d --wait --remove-orphans"]
    code, log, _ = run("up", fail="cosign verify")
    assert code != 0 and not any("compose" in x for x in log)


def images_set(d: Path, good: bool = True) -> str:
    name = f"keyconnect-server-images-{V}-{ARCH}.tar.gz"
    (d / name).write_bytes(b"images")
    digest = hashlib.sha256(b"images" if good else b"other").hexdigest()
    (d / "SHA256SUMS").write_text(f"{digest}  {name}\n")
    return name


def test_up_offline_checks_sha256sums_then_loads_and_never_pulls(server):
    d, run = server
    run("init")
    fill(d)
    images_set(d, good=False)
    code, log, out = run("up")
    assert code != 0 and "does not match SHA256SUMS" in out and log == []
    images_set(d)
    code, log, out = run("up")
    assert code == 0, out
    assert log == ["docker load -q", "docker compose up -d --wait --remove-orphans"]
    assert env_of(d)["COMPOSE_FILE"].endswith(":compose.release.yaml:compose.offline.yaml")


def test_upgrade_backs_up_first_and_a_failed_backup_changes_nothing(server):
    d, run = server
    run("init")
    fill(d)
    code, log, out = run("upgrade")
    assert code == 0, out
    assert [x for x in log if x.startswith("docker")] == [
        "docker compose exec -T backup /usr/local/bin/backup.sh now",
        "docker compose pull --quiet",
        "docker compose up -d --wait --remove-orphans",
    ]
    images_set(d)
    code, log, out = run("upgrade", fail="backup.sh")
    assert code != 0 and "nothing changed" in out
    assert log == ["docker compose exec -T backup /usr/local/bin/backup.sh now"]
    code, log, _ = run("upgrade")
    assert code == 0 and log[0].endswith("backup.sh now") and log[1] == "docker load -q"


def test_digests_file_is_the_release_workflow_shape(tmp_path):
    """The release workflow writes the digests JSON with one key per KeyConnect image except the installers."""
    f = tmp_path / "d.json"
    f.write_text(json.dumps(DIGESTS))
    out = subprocess.run(
        [
            sys.executable,
            str(ROOT / ".github/scripts/server_bundle.py"),
            "bundle",
            V,
            REG,
            "acme/kc",
            str(f),
            str(tmp_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    tb = Path(out.stdout.strip())
    assert tb.is_file() and server_bundle.check(tb, V) == []
