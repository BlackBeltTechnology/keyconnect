"""Live suite flake policy (protocol-conformance "Live suite accounts and flake policy", E186 / 4.21): the
`conformance-live` workflow retries a failing live test twice; outcomes fail,fail,pass pass the suite, and
fail,fail,fail count the test as failed after 3 attempts (non-zero exit, so the required check blocks the merge).
Runs the workflow's own pytest flags on a scripted test; no stack needed."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/conformance-live.yml"


def _workflow_flags() -> list[str]:
    line = next(x for x in WORKFLOW.read_text().splitlines() if "pytest tests/conformance" in x)
    m = re.search(r"--reruns (\d+)", line)
    assert m, line
    assert "--with pytest-rerunfailures" in line
    return ["--reruns", m.group(1)]


SCRIPTED = """
from pathlib import Path

OUTCOMES = {outcomes!r}
COUNT = Path(__file__).with_suffix(".count")


def test_live_turn():
    n = int(COUNT.read_text()) if COUNT.exists() else 0
    COUNT.write_text(str(n + 1))
    assert OUTCOMES[n] == "pass"
"""


@pytest.mark.parametrize(
    "outcomes, code, attempts",
    [(["fail", "fail", "pass"], 0, 3), (["fail", "fail", "fail", "pass"], 1, 3)],
    ids=["flake-passes", "three-failures-block"],
)
def test_reruns_policy(tmp_path, outcomes, code, attempts):
    test = tmp_path / "test_scripted.py"
    test.write_text(SCRIPTED.format(outcomes=outcomes))
    p = subprocess.run(
        [
            "uv",
            "run",
            "--with",
            "pytest-rerunfailures",
            "pytest",
            str(test),
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(tmp_path),
            *_workflow_flags(),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert p.returncode == code, p.stdout[-1500:]
    assert int(test.with_suffix(".count").read_text()) == attempts
