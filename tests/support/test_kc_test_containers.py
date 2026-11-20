"""The cleanup of test containers runs however the owning run ends (no Docker needed: the cleanup is a `touch`)."""

import os
import pathlib
import signal
import subprocess
import sys
import time

import pytest

HERE = pathlib.Path(__file__).parent
CHILD = """
import sys, time
sys.path.insert(0, sys.argv[1])
import kc_test_containers as kct
kct.on_exit(["touch", sys.argv[2]])
print("ready", flush=True)
if sys.argv[3] == "exit":
    sys.exit(0)
time.sleep(60)
"""


def _wait_for(path: pathlib.Path, timeout: float = 10) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.1)
    return False


@pytest.mark.parametrize("how", ["exit", signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGKILL])
def test_cleanup_runs_when_the_owner_ends(tmp_path, how):
    marker = tmp_path / "cleaned"
    mode = "exit" if how == "exit" else "wait"
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(HERE), str(marker), mode], stdout=subprocess.PIPE)
    assert child.stdout is not None and child.stdout.readline().strip() == b"ready"
    if how != "exit":
        os.kill(child.pid, how)
    child.wait(10)
    assert _wait_for(marker), f"cleanup did not run after {how}"


def test_labels_carry_run_and_owner():
    import kc_test_containers as kct

    labels = kct.labels()
    assert "com.keyconnect.test=1" in labels
    assert f"com.keyconnect.test.run={kct.RUN_ID}" in labels
    assert f"com.keyconnect.test.pid={os.getpid()}" in labels
    assert str(os.getpid()) in kct.RUN_ID
