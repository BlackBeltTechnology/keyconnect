"""L2 X420 (13.29): migrations run before keyconnect-api starts. `migrate` exiting 1 leaves the new keyconnect-api
never running; a `migrate` delayed 120 s holds keyconnect-api back until it exits 0. Restores the normal
keyconnect-api afterwards."""

import json
import subprocess
import tempfile
from datetime import datetime

import yaml
from kcstack import COMPOSE, ROOT

MIGRATE = ["/venv/bin/python", "-m", "keyconnect_api.jobs", "migrate"]


def run(*cmd: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=check)


def state(service: str) -> dict:
    ids = run(*COMPOSE, "ps", "-a", "-q", service).stdout.split()
    return json.loads(run("docker", "inspect", ids[0]).stdout)[0]["State"] if ids else {}


def up_with_migrate(command: list[str]) -> subprocess.CompletedProcess:
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
        yaml.safe_dump({"services": {"migrate": {"command": command}}}, f)
        f.flush()
        run(*COMPOSE, "rm", "-sf", "keyconnect-api")
        return run(*COMPOSE, "-f", f.name, "up", "-d", "--wait", "keyconnect-api", check=False)


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value[:26].rstrip("Z") + "+00:00")


def test_api_waits_for_a_successful_migrate(stack):
    try:
        failed = up_with_migrate(["sh", "-c", "exit 1"])
        assert failed.returncode != 0
        assert state("migrate")["ExitCode"] == 1
        api = state("keyconnect-api")
        assert api.get("Running") is not True and api.get("StartedAt", "0001").startswith("0001"), api

        delayed = up_with_migrate(["sh", "-c", f"sleep 120 && exec {' '.join(MIGRATE)}"])
        assert delayed.returncode == 0, delayed.stderr[-500:]
        mig, api = state("migrate"), state("keyconnect-api")
        assert mig["ExitCode"] == 0 and api["Running"] is True
        assert (ts(mig["FinishedAt"]) - ts(mig["StartedAt"])).total_seconds() >= 120
        assert ts(api["StartedAt"]) >= ts(mig["FinishedAt"])
    finally:
        run(*COMPOSE, "up", "-d", "--wait", "keyconnect-api")
