"""L2 web-security P309 (task 10.56): one web session's refresh is single-flight across 3 keyconnect-api replicas.

Needs the replicas overlay (`websec_replicas.yaml`: api-b + api-c); skipped without it. Requests go straight to
each replica's port with the session cookie. Keycloak stores REFRESH_TOKEN events for the test's duration, so the
token-endpoint refreshes are counted by Keycloak itself.
"""

import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from kcstack import wait_until
from test_websec_bff import Browser, admin, group, user  # noqa: F401 (fixtures)

RUNS, REQUESTS = 10, 50


def _port(service: str) -> int | None:
    project = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")
    ids = subprocess.run(
        ["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}",
         "--filter", f"label=com.docker.compose.service={service}"],
        capture_output=True, text=True, check=False,
    ).stdout.split()  # fmt: skip
    if not ids:
        return None
    out = subprocess.run(["docker", "port", ids[0], "8000/tcp"], capture_output=True, text=True, check=False).stdout
    return int(out.splitlines()[0].rsplit(":", 1)[1]) if out.strip() else None


@pytest.fixture(scope="module")
def replicas(stack) -> list[str]:
    ports = [_port(s) for s in ("keyconnect-api", "api-b", "api-c")]
    if None in ports:
        pytest.skip("needs api-b and api-c (tests/integration/websec_replicas.yaml, profile api-replica)")
    return [f"http://127.0.0.1:{p}" for p in ports]


@pytest.fixture
def refresh_events(admin):  # noqa: F811
    """Stores REFRESH_TOKEN(_ERROR) events while the test runs; yields a counter per user and type."""
    cfg = admin.get("/events/config").json()
    types = cfg.get("enabledEventTypes") or []
    extra = [t for t in ("REFRESH_TOKEN", "REFRESH_TOKEN_ERROR") if t not in types]
    admin.put("/events/config", json={**cfg, "enabledEventTypes": types + extra}).raise_for_status()

    def count(user_id: str, type_: str) -> int:
        return len(admin.get("/events", params={"user": user_id, "type": type_, "max": 1000}).json())

    yield count
    admin.put("/events/config", json=cfg).raise_for_status()


def test_refresh_is_single_flight_across_three_replicas(replicas, user, clock, refresh_events):  # noqa: F811
    b = Browser()
    b.sign_in(user["username"], user["password"])
    cookie = "; ".join(f"{k}={v}" for k, v in b.jar.items())
    gate = threading.Barrier(REQUESTS)

    def call(i: int) -> int:
        with httpx.Client(timeout=30) as c:
            gate.wait()
            return c.get(f"{replicas[i % 3]}/api/web/me", headers={"Cookie": cookie}).status_code

    with ThreadPoolExecutor(REQUESTS) as pool:
        for run in range(1, RUNS + 1):
            clock.advance(301)  # past the 5-minute access token
            codes = list(pool.map(call, range(REQUESTS)))
            assert codes == [200] * REQUESTS, (run, codes)
            assert wait_until(lambda run=run: refresh_events(user["id"], "REFRESH_TOKEN") >= run, timeout=10)
            assert refresh_events(user["id"], "REFRESH_TOKEN") == run, run
    assert refresh_events(user["id"], "REFRESH_TOKEN_ERROR") == 0
    assert b.get("/api/web/me").status_code == 200  # the session survived (no reuse detection)
