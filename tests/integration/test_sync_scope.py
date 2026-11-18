"""L2: tenant and admin scope on the real stack (identity). WP-sync, tasks 5.27-5.30.

People are Keycloak users (`test_sharing_api.Person`); keys come from the key route handler in the api container
(`test_sync_tenancy.key`). A routable account is WP-gateway's KcWorld account (fake provider) moved into a real
synced group.
"""

import httpx
import pytest
import redis
from kcstack import LITELLM, REDIS_KC_PORT, wait_until
from test_sharing_api import account, people
from test_sync_admin import _admin_role
from test_sync_events import admin_client, full_sync, mirror_group, new_group
from test_sync_tenancy import facts, key, responses
from test_websec_bff import Browser

NEEDS_GROUP = "Your account needs exactly one group"


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


@pytest.fixture
def routable(kc, rkc):
    """`routable(name, owner, gid)`: a KcWorld account serving `kc.model` in the real group `gid`."""
    added: list[tuple[str, str]] = []

    def make(name: str, owner: str, gid: str) -> str:
        aid = kc.account(name, owner, "unused")
        rkc.hset(f"kc:acct:{aid}", "group", gid)
        rkc.sadd(f"kc:group:{gid}:accounts", aid)
        added.append((gid, aid))
        return aid

    yield make
    for gid, aid in added:
        rkc.srem(f"kc:group:{gid}:accounts", aid)


def granted(kca, rkc, uid: str) -> dict:
    role = _admin_role(kca)
    kca.post(f"/users/{uid}/role-mappings/realm", json=[role]).raise_for_status()
    assert wait_until(lambda: rkc.hget(f"kc:user:{uid}", "is_admin") == "1", timeout=10)
    return role


def test_model_only_in_another_group_is_404_with_0_upstream_calls(kca, kc, fake, routable):
    """E312 (5.27): "platform" serves no M, "data" has a deployment for M -> 404 (frozen code
    `keyconnect_model_not_available`) by model name and by deployment id; the fake provider behind it gets 0 calls."""
    platform, data = new_group(kca, "scope-platform"), new_group(kca, "scope-data")
    full_sync()
    ana = people(kca, platform, "Ana")[0]
    dan = people(kca, data, "Dan")[0]
    d = routable("D", dan.id, data)
    secret = key(ana)
    for model in (kc.model, f"dep-{d}"):
        r = responses(secret, model)
        assert r.status_code == 404 and r.json()["error"]["type"] == "keyconnect_model_not_available", r.text
    assert fake.requests() == []


def test_admin_cannot_ask_for_another_groups_account(kca, rkc):
    """E313 (5.28): admin in "platform" asks for "data"'s shared account -> refused, 0 asks, owner 0 events."""
    platform, data = new_group(kca, "scope-platform"), new_group(kca, "scope-data")
    full_sync()
    adm = people(kca, platform, "Adm")[0]
    dan = people(kca, data, "Dan")[0]
    role = granted(kca, rkc, adm.id)
    try:
        a_data = account(dan)
        r = adm.ask(a_data)
        assert r.status_code in (403, 404), r.text
        f = facts(users=[adm.id, dan.id])
        assert f["asks"] == {} and f["events"][dan.id] == {}
    finally:
        kca.request("DELETE", f"/users/{adm.id}/role-mappings/realm", json=[role]).raise_for_status()


def test_admin_without_group_keeps_only_read_all(kca, rkc):
    """E314 (5.29): admin's key "ops" from "platform"; admin leaves "platform" -> after 60 s the key gets 401,
    POST /api/web/keys 403 "needs exactly one group", KPI scope all still 200."""
    platform = new_group(kca, "scope-platform")
    full_sync()
    adm = people(kca, platform, "Adm")[0]
    role = granted(kca, rkc, adm.id)
    try:
        secret = key(adm, "ops")
        b = Browser()
        b.sign_in(adm.username, adm.password)
        kca.delete(f"/users/{adm.id}/groups/{platform}").raise_for_status()
        assert wait_until(lambda: mirror_group(rkc, adm.id)[0] == "none", timeout=10)
        assert wait_until(lambda: responses(secret).status_code == 401, timeout=60)
        r = b.post("/api/web/keys", json={"name": "ops2"}, headers={"X-CSRF-Token": b.csrf()})
        assert r.status_code == 403 and r.json()["error"]["message"] == NEEDS_GROUP, r.text
        r = b.get("/api/web/kpi/overview", params={"scope": "all", "range": "24h"})
        assert r.status_code == 200, r.text
    finally:
        kca.request("DELETE", f"/users/{adm.id}/role-mappings/realm", json=[role]).raise_for_status()


def test_member_traffic_creates_no_litellm_user_and_one_team(kca, kc, litellm_admin, routable):
    """E315 (5.30): Ana's key used for 50 requests, then a sync -> 0 LiteLLM internal users for Ana, 1 team."""
    research = new_group(kca, "scope-research")
    full_sync()
    ana = people(kca, research, "Ana")[0]
    routable("R", ana.id, research)
    secret = key(ana)
    for _ in range(50):
        r = httpx.post(
            f"{LITELLM['a']}/v1/chat/completions",
            headers={"Authorization": f"Bearer {secret}"},
            json={"model": kc.model, "messages": [{"role": "user", "content": "hi"}]},
            timeout=60,
        )
        assert r.status_code == 200, r.text
    full_sync()
    users = litellm_admin["a"].get("/user/list", params={"page": 1, "page_size": 100}).json()["users"]
    assert [u for u in users if u["user_id"] == ana.id] == []
    teams = litellm_admin["a"].get("/team/list").json()
    assert len([t for t in teams if (t.get("metadata") or {}).get("kc_group_id") == research]) == 1


def test_admin_in_two_groups_reads_all_only(kca, rkc):
    """E3007 (5.50): admin in "platform" and "data" -> KPI scope all 200 with every group; scope me, scope
    group and key create 403 "needs exactly one group"."""
    platform, data = new_group(kca, "scope-platform"), new_group(kca, "scope-data")
    full_sync()
    adm = people(kca, platform, "Adm")[0]
    role = granted(kca, rkc, adm.id)
    try:
        b = Browser()
        b.sign_in(adm.username, adm.password)
        kca.put(f"/users/{adm.id}/groups/{data}").raise_for_status()
        assert wait_until(lambda: mirror_group(rkc, adm.id)[0] == "many", timeout=10)
        r = b.get("/api/web/kpi/overview", params={"scope": "all", "range": "24h"})
        assert r.status_code == 200, r.text
        for scope in ("me", "group"):
            r = b.get("/api/web/kpi/overview", params={"scope": scope, "range": "24h"})
            assert r.status_code == 403 and r.json()["error"]["message"] == NEEDS_GROUP, r.text
        r = b.post("/api/web/keys", json={"name": "ops"}, headers={"X-CSRF-Token": b.csrf()})
        assert r.status_code == 403 and r.json()["error"]["message"] == NEEDS_GROUP, r.text
    finally:
        kca.request("DELETE", f"/users/{adm.id}/role-mappings/realm", json=[role]).raise_for_status()
