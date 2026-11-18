"""L2: Keycloak changes reach keyconnect-api through the keyconnect-events SPI and the sync (identity).

Drives the `keyconnect` realm with the bootstrap admin (test port), reads the redis-kc mirror and
calls keyconnect-api's internal event route on its test port. `full_sync()` runs the 5-minute backstop
once inside the api container (no HTTP trigger exists by design).
"""

import json
import os
import subprocess
import time
import uuid

import httpx
import pytest
import redis
from kcstack import COMPOSE, KEYCLOAK_ADMIN, REDIS_KC_PORT, ROOT, wait_until
from keyconnect_api.identity.signature import HEADER, sign

API = f"http://127.0.0.1:{os.environ.get('KC_PORT_API', '18000')}"
REALM = "keyconnect"


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


class _AdminAuth(httpx.Auth):
    """Bootstrap-admin password grant; a fresh token on each 401 (master access tokens last 60 s)."""

    def __init__(self, stack):
        self.stack, self.token = stack, ""

    def _fetch(self) -> str:
        tok = httpx.post(
            f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": self.stack.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
                "password": self.stack["KC_BOOTSTRAP_ADMIN_PASSWORD"],
            },
        )
        tok.raise_for_status()
        return tok.json()["access_token"]

    def auth_flow(self, request):
        self.token = self.token or self._fetch()
        request.headers["Authorization"] = f"Bearer {self.token}"
        response = yield request
        if response.status_code == 401:
            self.token = self._fetch()
            request.headers["Authorization"] = f"Bearer {self.token}"
            yield request


def admin_client(stack) -> httpx.Client:
    """Keycloak admin REST client for the `keyconnect` realm (bootstrap admin)."""
    return httpx.Client(base_url=f"{KEYCLOAK_ADMIN}/admin/realms/{REALM}", auth=_AdminAuth(stack), timeout=15)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


def new_group(kc: httpx.Client, prefix: str) -> str:
    r = kc.post("/groups", json={"name": f"{prefix}-{uuid.uuid4().hex[:6]}"})
    r.raise_for_status()
    return r.headers["Location"].rsplit("/", 1)[1]


def new_user(kc: httpx.Client, prefix: str = "u") -> str:
    name = f"{prefix}-{uuid.uuid4().hex[:6]}"
    r = kc.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@sync.invalid",
            "firstName": prefix,
            "lastName": "Test",
        },
    )
    r.raise_for_status()
    return r.headers["Location"].rsplit("/", 1)[1]


def mirror_group(rkc: redis.Redis, uid: str) -> tuple[str | None, str | None]:
    h = rkc.hgetall(f"kc:user:{uid}")
    return h.get("group_state"), h.get("group_id")


def full_sync() -> None:
    subprocess.run(
        [
            *COMPOSE,
            "exec",
            "-T",
            "keyconnect-api",
            "/venv/bin/python",
            "-c",
            "import asyncio; from keyconnect_api.identity import service; asyncio.run(service.get().full())",
        ],
        check=True,
        cwd=ROOT,
        capture_output=True,
    )


def test_group_move_reaches_mirror_within_10s(kc, rkc):
    """Request right after a group move (identity); P302 shape for one move."""
    g1, g2 = new_group(kc, "platform"), new_group(kc, "data")
    uid = new_user(kc, "ana")
    kc.put(f"/users/{uid}/groups/{g1}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g1), timeout=10)
    start = time.monotonic()
    kc.delete(f"/users/{uid}/groups/{g1}").raise_for_status()
    kc.put(f"/users/{uid}/groups/{g2}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g2), timeout=10)
    assert time.monotonic() - start < 10
    assert uid in rkc.smembers(f"kc:group:{g2}:members")
    assert uid not in rkc.smembers(f"kc:group:{g1}:members")


def test_second_group_and_disable_reach_mirror(kc, rkc):
    g1, g2 = new_group(kc, "platform"), new_group(kc, "research")
    uid = new_user(kc, "ben")
    kc.put(f"/users/{uid}/groups/{g1}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g1), timeout=10)
    kc.put(f"/users/{uid}/groups/{g2}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid)[0] == "many", timeout=10)
    kc.put(f"/users/{uid}", json={"enabled": False}).raise_for_status()
    assert wait_until(lambda: rkc.hget(f"kc:user:{uid}", "enabled") == "0", timeout=10)


def test_admin_role_reaches_mirror(kc, rkc):
    uid = new_user(kc, "adm")
    role = kc.get("/roles/keyconnect-admin").json()
    kc.post(f"/users/{uid}/role-mappings/realm", json=[role]).raise_for_status()
    assert wait_until(lambda: rkc.hget(f"kc:user:{uid}", "is_admin") == "1", timeout=10)


def test_tampered_event_rejected_and_state_unchanged(stack, kc, rkc):
    """E320 (5.35): body changed after signing -> 4xx, membership unchanged."""
    g1 = new_group(kc, "platform")
    uid = new_user(kc, "ana")
    kc.put(f"/users/{uid}/groups/{g1}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g1), timeout=10)
    body = {"type": "group_membership", "realm": REALM, "time_ms": 1, "user_id": uid, "group_id": g1}
    sig = sign(stack["KEYCONNECT_EVENTS_HMAC_SECRET"].encode(), json.dumps(body).encode())
    tampered = json.dumps({**body, "group_id": "admins-group"}).encode()
    r = httpx.post(
        f"{API}/internal/keycloak-events", content=tampered, headers={"Content-Type": "application/json", HEADER: sig}
    )
    assert 400 <= r.status_code < 500
    time.sleep(1)
    assert mirror_group(rkc, uid) == ("one", g1)


def test_replayed_event_rereads_keycloak(stack, kc, rkc):
    """X331 (5.101): a captured "add Ana to platform" replayed after her move to "data" changes nothing."""
    g1, g2 = new_group(kc, "platform"), new_group(kc, "data")
    uid = new_user(kc, "ana")
    kc.put(f"/users/{uid}/groups/{g1}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g1), timeout=10)
    captured = json.dumps(
        {"type": "group_membership", "realm": REALM, "time_ms": 1, "user_id": uid, "group_id": g1}
    ).encode()
    kc.delete(f"/users/{uid}/groups/{g1}").raise_for_status()
    kc.put(f"/users/{uid}/groups/{g2}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g2), timeout=10)
    r = httpx.post(
        f"{API}/internal/keycloak-events",
        content=captured,
        headers={
            "Content-Type": "application/json",
            HEADER: sign(stack["KEYCONNECT_EVENTS_HMAC_SECRET"].encode(), captured),
        },
    )
    assert r.status_code == 202
    time.sleep(2)
    assert mirror_group(rkc, uid) == ("one", g2)


def test_lost_event_applied_by_full_sync(kc, rkc):
    """X303/X304 shape: a change the listener never delivered is applied by the backstop sync."""
    g1 = new_group(kc, "research")
    uid = new_user(kc, "cid")
    kc.put(f"/users/{uid}/groups/{g1}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", g1), timeout=10)
    rkc.delete(f"kc:user:{uid}")  # as if the event had never been applied
    rkc.srem(f"kc:group:{g1}:members", uid)
    kc.delete(f"/groups/{g1}").raise_for_status()
    full_sync()
    assert mirror_group(rkc, uid) == ("none", "")
