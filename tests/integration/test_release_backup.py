"""L2 backups on the running test stack: encrypted nightly dump (13.49), failure alert with Postgres unreachable
(13.50), `ops/restore-check.sh` with the wrong and the right key (13.52) and a truncated dump (13.51)."""

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest
from kcstack import COMPOSE, IMAGE_TAG, ROOT

PROJECT = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")
IDENTITY = ROOT / "ops/.backup-identity.txt"
DBS = ("litellm", "keyconnect", "keycloak")


def run(*cmd: str, check: bool = True, **kw) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(cmd), capture_output=True, text=True, check=check, **kw)


def in_backup(script: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run(*COMPOSE, "exec", "-T", "backup", "sh", "-c", script, check=check)


@pytest.fixture(scope="module")
def dump(stack, tmp_path_factory) -> tuple[str, str]:
    """One fresh dump set, copied to the host: (timestamp, host dir)."""
    out = in_backup("/usr/local/bin/backup.sh now").stdout
    ts = out.split("backup ok ")[1].split()[0]
    host = tmp_path_factory.mktemp("backups")
    for db in DBS:
        run("docker", "cp", f"{PROJECT}-backup-1:/backups/{db}-{ts}.dump.age", str(host))
    return ts, str(host)


def test_dump_is_encrypted_and_restorable_with_the_key(dump):
    """X441 (13.49): no key -> pg_restore fails and no plaintext dump header; with the key all three list."""
    ts, host = dump
    for db in DBS:
        raw = open(f"{host}/{db}-{ts}.dump.age", "rb").read(64)
        assert raw.startswith(b"age-encryption.org/v1") and b"PGDMP" not in raw
    f = f"/backups/keyconnect-{ts}.dump.age"
    assert in_backup(f"pg_restore -l {f}", check=False).returncode != 0
    identity = IDENTITY.read_text()
    marker = {"litellm": "LiteLLM_SpendLogs", "keyconnect": "audit_events", "keycloak": "realm"}
    for db in DBS:
        listing = run(
            *COMPOSE,
            "exec",
            "-T",
            "backup",
            "sh",
            "-c",
            f"cat > /tmp/id && age -d -i /tmp/id /backups/{db}-{ts}.dump.age | pg_restore -l; rm -f /tmp/id",
            input=identity,
        ).stdout
        assert f"TABLE public {marker[db]}" in listing or f'TABLE public "{marker[db]}"' in listing, db


def test_postgres_unreachable_posts_one_alert(stack):
    """X442 (13.50): Postgres unreachable at backup time -> exactly one backup_failure post to the webhook."""
    net = f"{PROJECT}_default"
    hook = f"kc-release-hook-{uuid.uuid4().hex[:6]}"
    run(
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        hook,
        "--network",
        net,
        "-v",
        f"{ROOT / 'tests/integration'}:/fake:ro",
        f"keyconnect/api:{IMAGE_TAG}",
        "/venv/bin/python",
        "/fake/websec_hook.py",
        "9100",
    )
    try:
        r = run(
            "docker",
            "run",
            "--rm",
            "--network",
            net,
            "--add-host",
            "postgres:192.0.2.1",
            "-e",
            "BACKUP_AGE_RECIPIENT=age1qyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqs3290gq",
            "-e",
            "PGHOST=postgres",  # the address backup.sh is given (the module sets it from slot db.admin.host)
            "-e",
            "PGCONNECT_TIMEOUT=2",
            "-e",
            f"KEYCONNECT_ALERT_WEBHOOK_URL=http://{hook}:9100/hook?token=t",
            f"keyconnect/backup:{IMAGE_TAG}",
            "now",
            check=False,
            timeout=120,
        )
        assert r.returncode != 0
        posts = json.loads(
            run(
                "docker",
                "exec",
                hook,
                "/venv/bin/python",
                "-c",
                "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:9100/_posts').read().decode())",
            ).stdout
        )
        bodies = [p["body"] for p in posts]
        assert [b["incident"] for b in bodies] == ["backup_failure"] and bodies[0]["status"] == "open"
    finally:
        run("docker", "rm", "-f", hook, check=False)


def _running() -> dict[str, str]:
    ids = run("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}").stdout.split()
    return {i: run("docker", "port", i, check=False).stdout for i in sorted(ids)}


def _restore_check(host: str, identity: str) -> subprocess.CompletedProcess[str]:
    """restore-check.sh with the slot's setup: ops/test-stack.sh N restore-check <dir> <identity>."""
    env = {k: v for k, v in os.environ.items() if k not in ("COMPOSE_PROJECT_NAME", "COMPOSE_FILE")}
    slot = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect-s0").rsplit("-s", 1)[-1]
    argv = [str(ROOT / "ops/test-stack.sh"), slot, "restore-check", host, identity]
    return run(*argv, check=False, env=env, timeout=1200)


def _throwaway_left() -> str:
    q = "label=com.docker.compose.project=keyconnect-restorecheck"
    return run("docker", "ps", "-aq", "--filter", q).stdout + run("docker", "volume", "ls", "-q", "--filter", q).stdout


def test_restore_check_wrong_key_fails_and_leaves_production(dump, tmp_path):
    """X444 (13.52): wrong key -> FAIL, non-zero, throwaway removed, running containers and ports unchanged."""
    _, host = dump
    before = _running()
    wrong = tmp_path / "wrong.txt"
    gen = run("docker", "run", "--rm", "--entrypoint", "age-keygen", f"keyconnect/backup:{IMAGE_TAG}")
    wrong.write_text(gen.stdout)
    r = _restore_check(host, str(wrong))
    assert r.returncode != 0 and "restore-check: FAIL" in r.stderr, r.stderr[-800:]
    assert _throwaway_left().strip() == ""
    assert _running() == before


def test_restore_check_truncated_dump_fails(dump, tmp_path):
    """X443 (13.51): the drill's restore step on a dump set with one truncated file -> FAIL, non-zero (the drill job
    fails, so the workflow's `alert` job opens the issue; tests/release checks that wiring). Good dump: next test."""
    ts, host = dump
    for db in DBS:
        data = (Path(host) / f"{db}-{ts}.dump.age").read_bytes()
        (tmp_path / f"{db}-{ts}.dump.age").write_bytes(data[: len(data) // 2] if db == "keyconnect" else data)
    r = _restore_check(str(tmp_path), str(IDENTITY))
    assert r.returncode != 0 and "keyconnect did not decrypt or restore" in r.stderr, r.stderr[-800:]
    assert _throwaway_left().strip() == ""


def test_restore_check_passes_on_a_good_dump(dump):
    """X443 (13.51) good dump / operator restore check happy path: the throwaway stack starts healthy from the dump."""
    _, host = dump
    before = _running()
    r = _restore_check(host, str(IDENTITY))
    assert r.returncode == 0 and "restore-check: PASS" in r.stdout, (r.stdout + r.stderr)[-1500:]
    assert _throwaway_left().strip() == ""
    assert _running() == before
