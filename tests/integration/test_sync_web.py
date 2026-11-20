"""L2: web and desktop routes resolve group and role from the synced membership store (identity).
WP-sync, tasks 5.6, 5.17, 5.18, 5.20, 5.21, 5.26.

People are Keycloak users (`test_sharing_api.Person`: kc-desktop bearer); web calls use a real BFF session
(`test_websec_bff.Browser.sign_in`) through Caddy. KPI rows are seeded in `request_events` (`test_kpi_api.seed`).
"""

import json
import uuid

import httpx
import pytest
import redis
from kcstack import REDIS_KC_PORT, other_api_replicas_paused, wait_until
from test_kpi_api import seed
from test_kpi_stream import sql
from test_sharing_api import Person, account, people, state
from test_sync_admin import _admin_role
from test_sync_events import admin_client, full_sync, mirror_group, new_group
from test_sync_keys import _team_of
from test_sync_tenancy import facts, key
from test_web_session import reset_signin_limit
from test_websec_bff import Browser

NEEDS_GROUP = "Your account needs exactly one group"


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


def web(p: Person) -> Browser:
    b = Browser()
    b.sign_in(p.username, p.password)
    return b


def kpi(b: Browser, scope: str) -> httpx.Response:
    return b.get("/api/web/kpi/overview", params={"scope": scope, "range": "24h"})


def test_role_and_group_come_from_the_store_not_the_token(kca, rkc):
    """E302 (5.17): Keycloak (and so any token claim) says keyconnect-admin + "data"; the store says member of
    "platform" -> KPI scope all 403 with no data, scope group counts only "platform" rows."""
    platform, data = new_group(kca, "web-platform"), new_group(kca, "web-data")
    full_sync()
    ben = people(kca, data, "Ben")[0]
    role = _admin_role(kca)
    kca.post(f"/users/{ben.id}/role-mappings/realm", json=[role]).raise_for_status()
    try:
        assert wait_until(lambda: rkc.hget(f"kc:user:{ben.id}", "is_admin") in ("1", "true", "True"), timeout=10)
        b = web(ben)
        seed(ben.id, platform, 7)
        seed(ben.id, data, 11)
        # the store disagrees with Keycloak until the next sync (what a stale or forged claim would look like); set
        # right before the reads, api-b paused: a backstop sync in between would put Keycloak's values back
        with other_api_replicas_paused():
            sql(
                f"update users set is_admin = false, group_id = '{platform}', group_state = 'one' where id = '{ben.id}'"
            )
            r = kpi(b, "all")
            assert r.status_code == 403 and "requests" not in r.text, r.text
            r = kpi(b, "group")
            assert r.status_code == 200 and r.json()["requests"] == 7, r.text
            assert data not in r.text
    finally:
        kca.request("DELETE", f"/users/{ben.id}/role-mappings/realm", json=[role]).raise_for_status()


def test_new_group_with_an_old_name_is_a_new_tenant(kca, rkc, litellm_admin):
    """E303 (5.18): "platform" (G1: 3 accounts, 2 keys, 500 request rows) deleted, a new "platform" (G2) gets
    Ben -> Ben sees 0 accounts, 0 keys, 0 requests; G2's LiteLLM team is a new team id."""
    name = f"platform-{uuid.uuid4().hex[:6]}"
    r = kca.post("/groups", json={"name": name})
    r.raise_for_status()
    g1 = r.headers["Location"].rsplit("/", 1)[1]
    full_sync()
    ana = people(kca, g1, "Ana")[0]
    for _ in range(3):
        account(ana)
    key(ana, "laptop"), key(ana, "ci")
    seed(ana.id, g1, 500)
    team1 = _team_of(litellm_admin, g1)
    kca.delete(f"/groups/{g1}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, ana.id)[0] == "none", timeout=10)
    r = kca.post("/groups", json={"name": name})
    r.raise_for_status()
    g2 = r.headers["Location"].rsplit("/", 1)[1]
    full_sync()
    ben = people(kca, g2, "Ben")[0]
    b = web(ben)
    assert b.get("/api/web/accounts").json() == []
    assert b.get("/api/web/keys").json() == []
    assert kpi(b, "group").json()["requests"] == 0
    assert _team_of(litellm_admin, g2) != team1 and g2 != g1


def test_subgroup_existence_alone_does_not_make_two_groups(kca):
    """E305 (5.20): member of parent "platform" only, "platform/infra" has other members -> 200 with the
    "platform" accounts."""
    platform = new_group(kca, "web-platform")
    r = kca.post(f"/groups/{platform}/children", json={"name": "infra"})
    r.raise_for_status()
    infra = r.headers["Location"].rsplit("/", 1)[1] if "Location" in r.headers else r.json()["id"]
    full_sync()
    ana = people(kca, platform, "Ana")[0]
    other = Person(kca, infra, "Ivo")
    acct = account(ana)
    r = web(ana).get("/api/web/accounts")
    assert r.status_code == 200, r.text
    assert [a["id"] for a in r.json()] == [acct]
    assert other.id


def test_two_groups_desktop_gets_403_and_no_asks(kca, rkc):
    """E306 (5.21): member of "platform" and "data" with a valid desktop bearer -> /api/app/accounts and
    POST /api/app/asks both 403 "needs exactly one group", no `accounts` field, 0 asks rows."""
    platform, data = new_group(kca, "web-platform"), new_group(kca, "web-data")
    full_sync()
    ana, ben = people(kca, platform, "Ana", "Ben")
    acct = account(ben)
    kca.put(f"/users/{ana.id}/groups/{data}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, ana.id)[0] == "many", timeout=10)
    r = ana.ask(acct)
    assert r.status_code == 403 and r.json()["error"]["message"] == NEEDS_GROUP, r.text
    assert facts(users=[ana.id])["asks"] == {}
    r = ana.req("GET", "/api/app/accounts")
    assert r.status_code == 403 and r.json()["error"]["message"] == NEEDS_GROUP, r.text
    assert "accounts" not in r.json()


def test_account_of_another_group_is_not_readable(kca):
    """E311 (5.26): a "platform" member asks for "data"'s account -> 403/404 with no field of it."""
    platform, data = new_group(kca, "web-platform"), new_group(kca, "web-data")
    full_sync()
    ana = people(kca, platform, "Ana")[0]
    dan = people(kca, data, "Dan")[0]
    a_data = account(dan, label="Data Claude")
    b = web(ana)
    for path in (f"/api/web/accounts/{a_data}", f"/api/web/usage?account={a_data}"):
        r = b.get(path)
        assert r.status_code in (403, 404), r.text
        body = json.dumps(r.json()) if r.headers.get("content-type", "").startswith("application/json") else r.text
        assert a_data not in body and "Data Claude" not in body and dan.id not in body


def test_admin_is_read_only_on_web_routes(kca):
    """E194 (5.6): an admin session cookie cannot revoke Ben's key or change Ben's limit via `/api/web/*`;
    the key stays active and the limit unchanged."""
    gid = new_group(kca, "web-platform")
    full_sync()
    ben, adm = people(kca, gid, "Ben", "Admin")
    role = _admin_role(kca)
    kca.post(f"/users/{adm.id}/role-mappings/realm", json=[role]).raise_for_status()
    try:
        acct = account(ben)
        r = ben.req("PUT", f"/api/app/accounts/{acct}/sharing", json={"sharing_enabled": True, "limit_pct": 40})
        assert r.status_code == 200, r.text
        limit = state(acct)["limit_pct"]
        reset_signin_limit()
        bb = web(ben)
        created = bb.post("/api/web/keys", json={"name": "laptop"}, headers={"X-CSRF-Token": bb.csrf()})
        assert created.status_code == 201, created.text
        kid = created.json()["id"]
        reset_signin_limit()
        a = web(adm)
        h = {"X-CSRF-Token": a.csrf()}
        tries = [
            a.request("DELETE", f"/api/web/keys/{kid}", headers=h),
            a.request("PUT", f"/api/web/accounts/{acct}/sharing", headers=h, json={"limit_pct": 80}),
            a.request("PUT", f"/api/web/accounts/{acct}", headers=h, json={"limit_pct": 80}),
        ]
        assert all(not 200 <= r.status_code < 300 for r in tries), [r.status_code for r in tries]
        (row,) = [k for k in bb.get("/api/web/keys").json() if k["id"] == kid]
        assert row["status"] == "active", row
        assert state(acct)["limit_pct"] == limit
    finally:
        kca.request("DELETE", f"/users/{adm.id}/role-mappings/realm", json=[role]).raise_for_status()
