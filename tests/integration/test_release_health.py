"""L2 P408 (13.26): with the production health check timing (every 10 s, 3 retries: the shared modules' timing,
docs/deploy/examples/_shared/modules), a `docker pause`d keyconnect-api shows unhealthy within 30 s. The test
stack runs exactly those modules, so the running keyconnect-api is paused as it is and unpaused afterwards."""

import json
import subprocess
import time

from kcstack import COMPOSE, ROOT


def run(*cmd: str, check: bool = True) -> str:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=check).stdout


def health(cid: str) -> str:
    return json.loads(run("docker", "inspect", cid))[0]["State"]["Health"]["Status"]


def test_paused_api_unhealthy_within_30s(stack):
    cid = run(*COMPOSE, "ps", "-q", "keyconnect-api").strip()
    check = json.loads(run("docker", "inspect", cid))[0]["Config"]["Healthcheck"]
    assert check["Interval"] == 10_000_000_000 and check["Retries"] == 3, check  # production timing (ns)
    assert health(cid) == "healthy"
    run("docker", "pause", cid)
    paused = time.monotonic()
    try:
        while health(cid) != "unhealthy" and time.monotonic() - paused < 45:
            time.sleep(0.5)
        took = time.monotonic() - paused
    finally:
        run("docker", "unpause", cid, check=False)
    deadline = time.monotonic() + 60
    while health(cid) != "healthy" and time.monotonic() < deadline:
        time.sleep(1)
    assert took <= 30, f"unhealthy after {took:.1f} s"
