"""L2 client IP: Caddy decides it (`KEYCONNECT_TRUSTED_PROXIES`, default none) and keyconnect-api takes
`X-Forwarded-For` only from Caddy. Observed in keyconnect-api's access log (unique 404 paths).

Tasks 10.41 (E398), 10.70 (X321), 5.9 (E197). 5.9 recreates the proxy with a trusted range and restores it.
"""

import json
import subprocess
import uuid

import httpx
import pytest
from kcstack import COMPOSE, PROXY, ROOT, wait_until, with_env

COMPOSE_W = [*COMPOSE[:-2], "-f", str(ROOT / "tests/integration/websec_compose.yaml"), *COMPOSE[-2:]]
TRUSTED = "KEYCONNECT_TRUSTED_PROXIES"
HOST = PROXY.split("//", 1)[1].split(":", 1)[0]


def run(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True, cwd=ROOT).stdout


def api_line(path: str) -> str:
    """keyconnect-api's access-log line for `path` (waits for it)."""
    found: list[str] = []

    def seen() -> bool:
        logs = run([*COMPOSE, "logs", "--no-color", "--since", "2m", "keyconnect-api"])
        found[:] = [line for line in logs.splitlines() if f" {path} " in line]
        return bool(found)

    assert wait_until(seen, 15), path
    return found[-1]


def network() -> dict:
    name = run([*COMPOSE, "ps", "-q", "keyconnect-api"]).strip()
    nets = json.loads(run(["docker", "inspect", name, "--format", "{{json .NetworkSettings.Networks}}"]))
    return next(iter(nets.values()))


def gateway() -> str:
    """The address host requests arrive from (Docker's bridge gateway)."""
    net = network()["NetworkID"]
    return json.loads(run(["docker", "network", "inspect", net, "--format", "{{json .IPAM.Config}}"]))[0]["Gateway"]


def container_ip(service: str) -> str:
    name = run([*COMPOSE, "ps", "-q", service]).strip()
    nets = json.loads(run(["docker", "inspect", name, "--format", "{{json .NetworkSettings.Networks}}"]))
    return next(iter(nets.values()))["IPAddress"]


def from_container(url: str, headers: dict[str, str]) -> None:
    """GET `url` from the fake-provider container (a neighbour on the compose network)."""
    code = (
        "import urllib.request, urllib.error\n"
        f"req = urllib.request.Request({url!r}, headers={headers!r})\n"
        "try: urllib.request.urlopen(req, timeout=10)\n"
        "except urllib.error.HTTPError: pass\n"
    )
    run([*COMPOSE, "exec", "-T", "fake-provider", "/venv/bin/python", "-c", code])


def marker() -> str:
    return f"/api/web/ipcheck-{uuid.uuid4().hex[:10]}"


def test_spoofed_header_through_caddy_is_replaced(stack):
    """E398 (default: no trusted proxy): the log shows the real remote address, not the sent header."""
    path = marker()
    httpx.get(f"{PROXY}{path}", headers={"X-Forwarded-For": "1.2.3.4"})
    line = api_line(path)
    assert "1.2.3.4" not in line and line.split("INFO:", 1)[-1].strip().startswith(f"{gateway()}:"), line


def test_neighbour_container_cannot_spoof_the_api(stack):
    """X321: a container calling keyconnect-api directly with X-Forwarded-For -> header ignored."""
    path = marker()
    from_container(f"http://keyconnect-api:8000{path}", {"X-Forwarded-For": "1.2.3.4"})
    line = api_line(path)
    assert "1.2.3.4" not in line and f"{container_ip('fake-provider')}:" in line, line


@pytest.fixture
def trusted_gateway():
    cidr = f"{gateway()}/32"
    up = ["up", "-d", "--no-deps", "--force-recreate", "--wait", "proxy"]
    try:
        subprocess.run([*with_env(COMPOSE_W, "proxy", {TRUSTED: cidr}), *up], capture_output=True, check=True, cwd=ROOT)
        yield cidr
    finally:
        subprocess.run([*with_env(COMPOSE_W, "proxy", {TRUSTED: ""}), *up], capture_output=True, check=True, cwd=ROOT)


def test_operator_trusted_proxy(trusted_gateway):
    """E197: from the trusted range the forwarded client is used; from elsewhere the peer address."""
    path = marker()
    httpx.get(f"{PROXY}{path}", headers={"X-Forwarded-For": "10.0.0.1"})
    assert "10.0.0.1:" in api_line(path)
    path = marker()
    from_container(f"http://proxy:80{path}", {"X-Forwarded-For": "10.0.0.1", "Host": HOST})
    line = api_line(path)
    assert "10.0.0.1" not in line and f"{container_ip('fake-provider')}:" in line, line
