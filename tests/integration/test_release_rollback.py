"""L2 rollback guard (3.69, 13.21): the database was migrated by 0.10.0 (`schema.release`); keyconnect-api 0.9.0
starts and serves, 0.8.0 exits non-zero with "rollback beyond one minor; restore the backup" (and its `migrate`
refuses too). Versions are simulated with the stack's api image and KEYCONNECT_VERSION."""

import json
import os
import subprocess
import time
import uuid

import pytest
from kcstack import COMPOSE, IMAGE_TAG

PROJECT = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")
MSG = "rollback beyond one minor; restore the backup"


def psql(query: str) -> str:
    cmd = [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "keyconnect", "-tAc", query]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def migrated_by_0_10(stack):
    before = psql("select value::text from settings where key = 'schema.release'")
    psql(
        "insert into settings (key, value, updated_at) values ('schema.release', '{\"version\": \"0.10.0\"}', now())"
        " on conflict (key) do update set value = excluded.value"
    )
    yield
    if before:
        psql(f"update settings set value = '{before}'::jsonb where key = 'schema.release'")
    else:
        psql("delete from settings where key = 'schema.release'")


def _api_env() -> list[str]:
    raw = subprocess.run(
        ["docker", "inspect", f"{PROJECT}-keyconnect-api-1", "--format", "{{json .Config.Env}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [e for e in json.loads(raw) if not e.startswith(("KEYCONNECT_VERSION=", "PATH="))]


def _run(version: str, *cmd: str, detach: bool = False) -> subprocess.CompletedProcess[str]:
    env = [a for e in _api_env() for a in ("-e", e)]
    name = f"kc-rollback-{version.replace('.', '-')}-{uuid.uuid4().hex[:4]}"
    args = [
        "docker",
        "run",
        "--name",
        name,
        "--network",
        f"{PROJECT}_default",
        *env,
        "-e",
        f"KEYCONNECT_VERSION={version}",
        *(["-d"] if detach else ["--rm"]),
        f"keyconnect/api:{IMAGE_TAG}",
        *cmd,
    ]
    return subprocess.run(args, capture_output=True, text=True, timeout=180, check=False)


def test_previous_minor_serves_two_minors_back_exits(migrated_by_0_10):
    started = _run("0.9.0", detach=True)
    name = None
    try:
        assert started.returncode == 0, started.stderr
        name = started.stdout.strip()
        healthy = False
        for _ in range(60):
            probe = subprocess.run(
                [
                    "docker",
                    "exec",
                    name,
                    "/venv/bin/python",
                    "-c",
                    "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')",
                ],
                capture_output=True,
                check=False,
            )
            if probe.returncode == 0:
                healthy = True
                break
            time.sleep(1)
        logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=False)
        assert healthy, logs.stderr[-1500:]
    finally:
        if name:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
    old = _run("0.8.0")
    assert old.returncode != 0 and MSG in old.stdout + old.stderr, (old.stdout + old.stderr)[-1500:]
    job = _run("0.8.0", "/venv/bin/python", "-m", "keyconnect_api.jobs", "migrate")
    assert job.returncode != 0 and MSG in job.stdout + job.stderr
    assert json.loads(psql("select value::text from settings where key = 'schema.release'"))["version"] == "0.10.0"
