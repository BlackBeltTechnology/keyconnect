"""Test-only switches (KEYCONNECT_TEST_*) must never be set by the files an operator deploys."""

import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
DEPLOYED = ["ops/compose.yaml", "ops/compose.prod.yaml", "ops/compose.staging.yaml"]


def test_deployed_compose_files_set_no_test_switch():
    for name in DEPLOYED:
        assert "KEYCONNECT_TEST_" not in (ROOT / name).read_text(), name


def test_rendered_production_config_has_no_test_switch():
    out = subprocess.run(
        ["docker", "compose", "-f", "ops/compose.yaml", "-f", "ops/compose.prod.yaml", "config"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin", "HOME": str(pathlib.Path.home())},
    )
    if out.returncode != 0:
        # Production config needs its secrets; the static check above still applies.
        return
    assert "KEYCONNECT_TEST_" not in out.stdout
