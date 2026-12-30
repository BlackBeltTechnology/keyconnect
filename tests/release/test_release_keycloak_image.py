"""The Keycloak image: theme and realm export only, no event listener SPI (keyconnect-owns-membership 3.2: KeyConnect
reads nothing from Keycloak but sign-in); the release workflow builds every image (the check) before the step that
pushes it, so a failed build pushes nothing."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


def test_keycloak_image_has_no_event_listener():
    dockerfile = (ROOT / "ops/keycloak/Dockerfile").read_text()
    assert "keyconnect-events" not in dockerfile and "maven" not in dockerfile.lower()
    assert not (ROOT / "ops/keycloak/spi").exists()


@pytest.mark.skipif(not shutil.which("docker"), reason="docker CLI not found")
def test_keycloak_image_builds():
    r = subprocess.run(
        ["docker", "build", "-q", "--target", "builder", "-f", "ops/keycloak/Dockerfile", "."],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert r.returncode == 0, r.stderr[-800:]


def test_release_builds_keycloak_before_pushing_it():
    job = load("release.yml")["jobs"]["images"]
    assert "keycloak" in job["strategy"]["matrix"]["name"]
    uses = [s.get("with", {}) for s in job["steps"]]
    check = next(i for i, w in enumerate(uses) if w.get("load") is True)
    push = next(i for i, w in enumerate(uses) if w.get("push") is True)
    assert check < push and "push" not in uses[check]
    assert uses[check]["file"] == uses[push]["file"] == "ops/${{ matrix.name }}/Dockerfile"
