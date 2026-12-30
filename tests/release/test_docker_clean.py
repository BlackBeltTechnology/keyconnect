"""ops/docker-clean.sh removes only what KeyConnect's test tooling leaves behind, plus Docker's own garbage:
slot images of slots with no containers, exited example-leg containers, dangling images, build cache older than
3 days, unused anonymous volumes. Never named volumes, never images of running slots or other projects."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "ops/docker-clean.sh"

FAKE = """#!/bin/sh
echo "$*" >> "$LOG"
case "$1 $2" in
  "ps -a") [ "$3" = "--format" ] && printf 'keyconnect-s2\\nwebshop\\nkeyconnect-staging\\n' ;;
  "images --format") printf 'keyconnect/api:s2\\nkeyconnect/api:s4\\nkeyconnect-local/keyconnect-litellm:s4\\n'
                     printf 'webshop/app:s4\\nkeyconnect/api:latest\\n' ;;
esac
case "$*" in
  *"name=^kcex-"*) printf 'c0ffee\\n' ;;
esac
exit 0
"""


def run(tmp_path: Path, *args: str) -> list[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(FAKE)
    docker.chmod(0o755)
    log = tmp_path / "log"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "LOG": str(log)}
    r = subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return log.read_text().splitlines() if log.exists() else []


def test_removes_only_unused_slot_images_and_docker_garbage(tmp_path):
    calls = run(tmp_path)
    assert "rmi keyconnect/api:s4" in calls and "rmi keyconnect-local/keyconnect-litellm:s4" in calls
    assert not any(c.startswith("rmi") and (":s2" in c or "webshop" in c or ":latest" in c) for c in calls)
    assert "rm c0ffee" in calls  # exited example-leg container
    assert "image prune -f" in calls
    assert "builder prune -f --filter until=72h" in calls
    assert "volume prune -f" in calls  # anonymous, unused volumes only (Docker's default)
    assert not any("volume rm" in c or "prune -a" in c or "--all" in c or "system prune" in c for c in calls)


def test_dry_run_changes_nothing(tmp_path):
    calls = run(tmp_path, "--dry-run")
    assert not any(c.startswith(("rmi", "rm ", "image prune", "builder prune", "volume prune")) for c in calls)
