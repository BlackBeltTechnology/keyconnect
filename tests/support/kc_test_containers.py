"""Docker containers started by tests: labelled, owned by this pytest process, removed when it ends.

Every container gets `--rm` and the labels `com.keyconnect.test=1`, `com.keyconnect.test.run=<run id>`,
`com.keyconnect.test.pid=<owner pid>` and `com.keyconnect.test.host=<hostname>`; its name contains the run id.
Cleanup runs on fixture teardown, atexit, SIGTERM/SIGHUP, and from a detached reaper process that waits for this
process to die (covers `kill -9` and a killed agent). At start, labelled containers of this host whose owner pid is
gone are removed, so concurrent runs never touch each other's containers. `ops/test-containers.sh` lists/cleans them.
"""

import atexit
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from typing import Any

LABEL = "com.keyconnect.test"
PID = os.getpid()
HOST = socket.gethostname()
RUN_ID = f"{PID}-{uuid.uuid4().hex[:6]}"
RUN_CLEANUP = ["sh", "-c", f"docker ps -aq --filter label={LABEL}.run={RUN_ID} | xargs docker rm -f >/dev/null 2>&1"]

_REAPER = """
import os, subprocess, sys, time
pid, cmd = int(sys.argv[1]), sys.argv[2:]
while True:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        break
    except PermissionError:
        pass
    time.sleep(1)
subprocess.run(cmd, capture_output=True, check=False)
"""

_cleanups: list[list[str]] = []
_hooked: list[bool] = []  # set once atexit and the signal handlers are installed


def docker_ok() -> bool:
    return (
        bool(shutil.which("docker"))
        and subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0
    )


def labels() -> list[str]:
    """`docker run` arguments that mark a container as owned by this test run."""
    out = []
    for k, v in (("", "1"), (".run", RUN_ID), (".pid", str(PID)), (".host", HOST)):
        out += ["--label", f"{LABEL}{k}={v}"]
    return out


def owned() -> list[str]:
    """`labels()` for a `docker run -d` a test starts itself; the run's cleanup removes it however the run ends."""
    on_exit(RUN_CLEANUP)
    return labels()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reap_stale() -> None:
    """Remove labelled containers of this host whose owner process is gone (an aborted earlier run)."""
    fmt = f'{{{{.ID}}}} {{{{.Label "{LABEL}.pid"}}}} {{{{.Label "{LABEL}.host"}}}}'
    out = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"label={LABEL}=1", "--format", fmt],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    stale = []
    for line in out.splitlines():
        cid, pid, host = ([*line.split(), "", ""])[:3]
        if host == HOST and pid.isdigit() and not _alive(int(pid)):
            stale.append(cid)
    if stale:
        subprocess.run(["docker", "rm", "-f", *stale], capture_output=True, check=False)


def _run_cleanups() -> None:
    while _cleanups:
        subprocess.run(_cleanups.pop(), capture_output=True, check=False)


def _on_signal(signum: int, _frame: Any) -> None:
    _run_cleanups()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def on_exit(cmd: list[str]) -> None:
    """Run `cmd` when this process ends however it ends (atexit, SIGTERM/SIGHUP, or killed: the reaper)."""
    if cmd in _cleanups:
        return
    _cleanups.append(cmd)
    subprocess.Popen(
        [sys.executable, "-c", _REAPER, str(PID), *cmd],
        start_new_session=True,  # survives Ctrl-C to the process group and the death of this process
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if not _hooked:
        _hooked.append(True)
        atexit.register(_run_cleanups)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            if signal.getsignal(sig) is signal.SIG_DFL:
                signal.signal(sig, _on_signal)


def cleanup(cmd: list[str]) -> None:
    """Run a cleanup registered with `on_exit` now (normal teardown)."""
    if cmd in _cleanups:
        _cleanups.remove(cmd)
    subprocess.run(cmd, capture_output=True, check=False)


def start(kind: str, image: str, port: int, *args: str, env: tuple[str, ...] = ()) -> int:
    """`docker run -d --rm` a labelled container named kc-test-<kind>-<run id>; returns its published host port."""
    name = f"kc-test-{kind}-{RUN_ID}"
    on_exit(RUN_CLEANUP)
    run = ["docker", "run", "-d", "--rm", "--name", name, *labels()]
    for e in env:
        run += ["-e", e]
    subprocess.run([*run, "-p", f"127.0.0.1::{port}", image, *args], check=True, capture_output=True)
    out = subprocess.run(["docker", "port", name, f"{port}/tcp"], check=True, capture_output=True, text=True)
    return int(out.stdout.strip().splitlines()[0].rsplit(":", 1)[1])


def wait(ready: Callable[[], bool], timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while not ready():
        if time.monotonic() > deadline:
            raise TimeoutError(f"{what} not ready after {timeout:.0f}s")
        time.sleep(0.2)
