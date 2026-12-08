"""L2 local model cost map, with egress capture: `raw.githubusercontent.com` resolves (extra_hosts) to a capture
container on the compose network that counts every TCP connection on 80/443.
E499 (13.19): LiteLLM forced to its bundled map refuses to start, exits non-zero, 0 connections to GitHub.
X421 (13.30) moved to L1: with deploy.sh the start order is the modules' (litellm after a healthy
keyconnect-api), tested in ops/deploy/tests/test_examples.py. Restores the stack."""

import json
import subprocess
import tempfile
from collections.abc import Iterator

import kc_test_containers as kct
import pytest
import yaml
from kcstack import COMPOSE, IMAGE_TAG, ROOT

CAPTURE = """
import socket, threading
def serve(port):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("0.0.0.0", port)); s.listen()
    while True:
        c, _ = s.accept(); print("egress", port, flush=True); c.close()
for p in (80, 443):
    threading.Thread(target=serve, args=(p,), daemon=True).start()
threading.Event().wait()
"""


def run(*cmd: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=check, timeout=timeout)


def inspect(cid: str) -> dict:
    return json.loads(run("docker", "inspect", cid).stdout)[0]


@pytest.fixture
def egress() -> Iterator[tuple[str, str]]:
    """(capture container id, overlay file that points GitHub at it from litellm)."""
    net = next(iter(inspect(run(*COMPOSE, "ps", "-q", "proxy").stdout.strip())["NetworkSettings"]["Networks"]))
    image = f"keyconnect/api:{IMAGE_TAG}"
    cid = run("docker", "run", "-d", *kct.owned(), "--network", net, image, "/venv/bin/python", "-c", CAPTURE)
    cid = cid.stdout.strip()
    ip = inspect(cid)["NetworkSettings"]["Networks"][net]["IPAddress"]
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
        hosts = [f"raw.githubusercontent.com:{ip}", f"github.com:{ip}"]
        yaml.safe_dump({"services": {"litellm": {"extra_hosts": hosts}}}, f)
        f.flush()
        try:
            yield cid, f.name
        finally:
            run("docker", "rm", "-f", cid, check=False)


def connections(cid: str) -> int:
    return run("docker", "logs", cid).stdout.count("egress")


def test_bundled_map_refused_without_reaching_github(stack, egress):
    cid, overlay = egress
    p = run(
        *COMPOSE,
        "-f",
        overlay,
        "run",
        "--rm",
        "--no-deps",
        "-T",
        "-e",
        "LITELLM_LOCAL_MODEL_COST_MAP=True",
        "litellm",
        check=False,
    )
    assert p.returncode != 0
    assert "served model map is missing" in p.stdout + p.stderr
    assert connections(cid) == 0
    probe = "import socket; socket.create_connection(('raw.githubusercontent.com', 443), 5).close()"
    run(
        *COMPOSE,
        "-f",
        overlay,
        "run",
        "--rm",
        "--no-deps",
        "-T",
        "--entrypoint",
        "/app/.venv/bin/python",
        "litellm",
        "-c",
        probe,
    )
    assert connections(cid) == 1  # the capture sees what LiteLLM would have sent
