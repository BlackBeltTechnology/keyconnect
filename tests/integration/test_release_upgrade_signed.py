"""L2 `ops/upgrade.sh` against the running stack with a real registry and real cosign signatures
(X426 13.34, X436 13.44). A local `registry:2` holds the five KeyConnect images of 0.9.1 (small stand-ins: only
their signatures matter, the script must stop before any pull). Every case must leave the running containers as
they were. Needs the cosign CLI (`cosign` on PATH or KC_COSIGN=<binary>); skipped otherwise.
Key-signed test images are not in the public transparency log, so the test's cosign shim verifies without it."""

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import kc_test_containers as kct
import pytest
from kcstack import COMPOSE, ROOT, wait_until

NAMES = ["api", "litellm", "keycloak", "backup", "installers"]
COSIGN = os.environ.get("KC_COSIGN") or shutil.which("cosign")
pytestmark = pytest.mark.skipif(not COSIGN, reason="cosign CLI not found (set KC_COSIGN)")


def run(*cmd: str, check: bool = True, env: dict | None = None, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=check, env=env, timeout=600)


def running() -> dict[str, str]:
    """container id -> image id of every container of the stack."""
    ids = run(*COMPOSE, "ps", "-q").stdout.split()
    return {i: json.loads(run("docker", "inspect", i).stdout)[0]["Image"] for i in ids}


class Registry:
    def __init__(self, work: Path):
        self.work = work
        # all interfaces: Docker Desktop's daemon (in its VM) cannot push to a port bound to the host's loopback only
        cid = run("docker", "run", "-d", *kct.owned(), "-p", "0:5000", "registry:2").stdout.strip()
        self.cid = cid
        port = run("docker", "port", cid, "5000/tcp").stdout.splitlines()[0].split(":")[-1].strip()
        self.host = f"localhost:{port}"
        assert wait_until(lambda: run("curl", "-sf", f"http://{self.host}/v2/", check=False).returncode == 0, 20)
        self.cosign_env = {**os.environ, "COSIGN_PASSWORD": ""}
        for who in ("release", "other"):
            run(COSIGN, "generate-key-pair", "--output-key-prefix", who, env=self.cosign_env, cwd=work)

    def image(self, name: str, version: str = "0.9.1") -> str:
        return f"{self.host}/keyconnect-{name}:{version}"

    def push(self, name: str) -> str:
        ref = self.image(name)
        build = f"FROM redis:7.4-alpine\nLABEL org.keyconnect.test={name}\n"
        subprocess.run(
            ["docker", "build", "-q", "-t", ref, "-"], input=build, text=True, check=True, capture_output=True
        )
        run("docker", "push", "-q", ref)
        return run("docker", "inspect", "--format", "{{index .RepoDigests 0}}", ref).stdout.strip()

    def sign(self, digest_ref: str, who: str = "release") -> None:
        key = str(self.work / f"{who}.key")
        run(COSIGN, "sign", "--yes", "--tlog-upload=false", "--key", key, digest_ref, env=self.cosign_env)

    def close(self) -> None:
        run("docker", "rm", "-f", self.cid, check=False)
        for name in NAMES:
            run("docker", "rmi", self.image(name), check=False)


@pytest.fixture(scope="module")
def registry() -> Iterator[Registry]:
    with tempfile.TemporaryDirectory() as d:
        reg = Registry(Path(d))
        try:
            reg.digests = {n: reg.push(n) for n in NAMES}
            yield reg
        finally:
            reg.close()


def upgrade(reg: Registry, tmp: Path, *overlays: str) -> subprocess.CompletedProcess:
    """Runs a copy of ops/upgrade.sh whose `docker compose` is the test stack (plus overlays) at 0.9.1."""
    ops = tmp / "ops"
    ops.mkdir(parents=True)
    shutil.copy(ROOT / "ops/upgrade.sh", ops / "upgrade.sh")
    env_lines = (ROOT / "ops/.env").read_text().splitlines()
    env_lines += ["KEYCONNECT_VERSION=0.9.1", f"KEYCONNECT_REGISTRY={reg.host}", "KEYCONNECT_COSIGN_KEY=release.pub"]
    (ops / ".env").write_text("\n".join(env_lines) + "\n")
    shutil.copy(reg.work / "release.pub", ops / "release.pub")
    shim = tmp / "bin"
    shim.mkdir()
    (shim / "cosign").write_text(
        f'#!/bin/sh\nif [ "$1" = verify ]; then shift; exec "{COSIGN}" verify --insecure-ignore-tlog=true "$@"; fi\n'
        f'exec "{COSIGN}" "$@"\n'
    )
    (shim / "cosign").chmod(0o755)
    files = [str(ROOT / "ops/compose.yaml"), str(ROOT / "ops/compose.test.yaml"), *overlays]
    env = {
        **os.environ,
        "PATH": f"{shim}:{os.environ['PATH']}",
        "COMPOSE_FILE": ":".join(files),
        "COMPOSE_PROFILES": "replicas",
    }
    env.pop("KEYCONNECT_REGISTRY", None)
    return run("sh", str(ops / "upgrade.sh"), check=False, env=env)


def test_unsigned_or_foreign_signed_image_stops_before_pull(stack, registry, tmp_path):
    """X426 (13.34): keycloak unsigned, others signed -> stop; then keycloak signed by another key -> stop."""
    for name in NAMES:
        if name != "keycloak":
            registry.sign(registry.digests[name])
    before = running()
    p = upgrade(registry, tmp_path / "a")
    assert p.returncode == 1 and "keyconnect-keycloak:0.9.1 does not verify" in p.stderr, p.stderr[-500:]
    assert "pulling" not in p.stdout and "backup" not in p.stdout
    registry.sign(registry.digests["keycloak"], who="other")
    p = upgrade(registry, tmp_path / "b")
    assert p.returncode == 1 and "keyconnect-keycloak:0.9.1 does not verify" in p.stderr, p.stderr[-500:]
    assert running() == before


def test_backup_path_full_stops_before_pull(stack, registry, tmp_path):
    """X436 (13.44): every image verifies, the pre-upgrade backup fails on a full backup path -> stop."""
    for name in NAMES:
        registry.sign(registry.digests[name])
    full = tmp_path / "full.yaml"
    # `!override` replaces the whole volume list: a merged entry would keep the real `backups` volume (on the
    # Docker host's disk) at /backups. Never write to /backups unless it is the 64 KiB tmpfs.
    full.write_text(
        "services:\n  backup:\n    volumes: !override\n      - {type: tmpfs, target: /backups, tmpfs: {size: 65536}}\n"
    )
    # a fresh container: on recreate Compose carries the old container's /backups volume over the tmpfs
    run(*COMPOSE, "rm", "-sfv", "backup")
    run(*COMPOSE, "-f", str(full), "up", "-d", "--wait", "--no-deps", "backup")
    try:
        bid = run(*COMPOSE, "ps", "-q", "backup").stdout.strip()
        mounts = [m.split() for m in run("docker", "exec", bid, "cat", "/proc/mounts").stdout.splitlines()]
        backups = [m for m in mounts if m[1] == "/backups"]
        assert len(backups) == 1 and backups[0][2] == "tmpfs" and "size=64k" in backups[0][3], backups
        # bounded write (1 MiB) even if the guard above were wrong
        run("docker", "exec", bid, "sh", "-c", "head -c 1048576 /dev/zero > /backups/filler || true")
        before = running()
        p = upgrade(registry, tmp_path / "c", str(full))
        assert p.returncode == 1 and "pre-upgrade backup failed" in p.stderr, (p.stdout[-500:], p.stderr[-500:])
        assert "verifying signatures" in p.stdout and "pulling" not in p.stdout
        assert running() == before
    finally:
        run(*COMPOSE, "rm", "-sfv", "backup")
        run(*COMPOSE, "up", "-d", "--wait", "--no-deps", "backup")
