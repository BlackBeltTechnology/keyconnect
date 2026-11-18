"""L2 P408 (13.26): with the production health check timing (compose.prod.yaml `x-health`), a `docker pause`d
keyconnect-api shows unhealthy within 30 s. Recreates keyconnect-api with the production timing for the test and
with the test stack's own afterwards."""

import json
import subprocess
import tempfile
import time

import yaml
from kcstack import COMPOSE, ROOT


def run(*cmd: str, check: bool = True) -> str:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=check).stdout


class ComposeLoader(yaml.SafeLoader):
    """Reads compose files with `!reset`/`!override` tags (their values are not needed here)."""


ComposeLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


def health(cid: str) -> str:
    return json.loads(run("docker", "inspect", cid))[0]["State"]["Health"]["Status"]


def test_paused_api_unhealthy_within_30s(stack):
    prod = yaml.load((ROOT / "ops/compose.prod.yaml").read_text(), ComposeLoader)["x-health"]
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
        yaml.safe_dump({"services": {"keyconnect-api": {"healthcheck": {**prod, "start_period": "0s"}}}}, f)
        f.flush()
        run(*COMPOSE, "-f", f.name, "up", "-d", "--wait", "--no-deps", "keyconnect-api")
        cid = run(*COMPOSE, "ps", "-q", "keyconnect-api").strip()
        assert health(cid) == "healthy"
        run("docker", "pause", cid)
        paused = time.monotonic()
        try:
            while health(cid) != "unhealthy" and time.monotonic() - paused < 45:
                time.sleep(0.5)
            took = time.monotonic() - paused
        finally:
            run("docker", "unpause", cid, check=False)
            run(*COMPOSE, "up", "-d", "--wait", "--no-deps", "keyconnect-api")
    assert took <= 30, f"unhealthy after {took:.1f} s"
