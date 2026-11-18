"""E484 (13.6), without-jar half: building the Keycloak image without `keyconnect-events.jar` fails, and the release
workflow builds every image (the check) before the step that pushes it, so a failed build pushes nothing. The
with-jar half (started Keycloak lists and enables the listener) is L2 `test_release_keycloak_events.py`."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


@pytest.mark.skipif(not shutil.which("docker"), reason="docker CLI not found")
def test_keycloak_build_without_jar_fails(tmp_path):
    # the named context replaces the Dockerfile's `spi` stage with one that built no jar
    (tmp_path / "spi/target").mkdir(parents=True)
    cmd = ["docker", "build", "-q", "--target", "builder", "--build-context", f"spi={tmp_path}"]
    r = subprocess.run(
        [*cmd, "-f", "ops/keycloak/Dockerfile", "."],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert r.returncode != 0 and "keyconnect-events.jar" in r.stderr and "not found" in r.stderr, r.stderr[-800:]


def test_release_builds_keycloak_before_pushing_it():
    job = load("release.yml")["jobs"]["images"]
    assert "keycloak" in job["strategy"]["matrix"]["name"]
    uses = [s.get("with", {}) for s in job["steps"]]
    check = next(i for i, w in enumerate(uses) if w.get("load") is True)
    push = next(i for i, w in enumerate(uses) if w.get("push") is True)
    assert check < push and "push" not in uses[check]
    assert uses[check]["file"] == uses[push]["file"] == "ops/${{ matrix.name }}/Dockerfile"
