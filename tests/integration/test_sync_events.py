"""L2: membership changes made in KeyConnect reach the redis-kc mirror in the same request; Keycloak changes have
no effect (keyconnect-owns-membership). Also the shared helpers of the L2 suites: `admin_client` (Keycloak admin REST,
accounts only), `new_user` (Keycloak account + KeyConnect record), `new_group` (KeyConnect group), `mirror_group`.
"""

import os
import subprocess
import time
import uuid

import httpx
import kcmembership as members
import pytest
import redis
from kcstack import COMPOSE, KEYCLOAK_ADMIN, REDIS_KC_PORT, ROOT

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


def new_group(kc: httpx.Client | None, prefix: str) -> str:
    """A KeyConnect group (`kc` unused: groups are KeyConnect records)."""
    return members.group(f"{prefix}-{uuid.uuid4().hex[:6]}")


def new_user(kc: httpx.Client, prefix: str = "u") -> str:
    name = f"{prefix}-{uuid.uuid4().hex[:6]}"
    r = kc.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@example.com",
            "emailVerified": True,
            "firstName": prefix,
            "lastName": "Test",
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    members.user(uid, f"{name}@example.com", f"{prefix} Test")  # the record a first sign-in creates
    return uid


def mirror_group(rkc: redis.Redis, uid: str) -> tuple[str | None, str | None]:
    h = rkc.hgetall(f"kc:user:{uid}")
    return h.get("group_state"), h.get("group_id")


def full_sync() -> None:
    """One reconcile pass (pending effects, keys, seats, LiteLLM drift) in the api container; there is no Keycloak
    sync any more."""
    subprocess.run(
        [
            *COMPOSE,
            "exec",
            "-T",
            "keyconnect-api",
            "/venv/bin/python",
            "-c",
            "import asyncio; from keyconnect_api.identity import service; asyncio.run(service.get().tick())",
        ],
        check=True,
        cwd=ROOT,
        capture_output=True,
    )


def test_group_move_reaches_mirror_at_once(kc, rkc):
    """membership "Move takes effect on the next request": the mirror is written before the change answers."""
    g1, g2 = new_group(kc, "platform"), new_group(kc, "data")
    uid = new_user(kc, "ana")
    members.home(uid, g1)
    assert mirror_group(rkc, uid) == ("one", g1)
    members.home(uid, g2)
    assert mirror_group(rkc, uid) == ("one", g2)
    assert uid in rkc.smembers(f"kc:group:{g2}:members")
    assert uid not in rkc.smembers(f"kc:group:{g1}:members")


def test_ask_only_group_keeps_the_home_and_suspension_reaches_mirror(kc, rkc):
    g1, g2 = new_group(kc, "platform"), new_group(kc, "research")
    uid = new_user(kc, "ben")
    members.join(uid, g1)
    members.join(uid, g2)  # ask-only
    assert mirror_group(rkc, uid) == ("one", g1)
    members.grant(new_user(kc, "boss"))  # someone else stays admin
    members.suspend(uid)
    assert rkc.hget(f"kc:user:{uid}", "enabled") == "0"


def test_changes_in_keycloak_have_no_effect(kc, rkc):
    """membership "Keycloak only authenticates": a Keycloak group or realm role grants nothing in KeyConnect."""
    uid = new_user(kc, "eve")
    r = kc.post("/groups", json={"name": f"kcgroup-{uuid.uuid4().hex[:6]}"})
    r.raise_for_status()
    kc.put(f"/users/{uid}/groups/{r.headers['Location'].rsplit('/', 1)[1]}").raise_for_status()
    time.sleep(2)
    assert members.show(uid) == {"user": uid, "home_group": None, "status": "active"}
    assert kc.get("/roles/keyconnect-admin").status_code == 404  # the realm role is gone
    assert rkc.hget(f"kc:user:{uid}", "group_id") in (None, "")


def test_internal_event_route_is_gone(stack):
    assert httpx.post(f"{API}/internal/keycloak-events", json={}).status_code in (404, 405)  # no such route
