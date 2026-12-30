"""L2: the KeyConnect plugin's writes on the real stack (admin-plugin; tasks 6.2, 6.9, 6.15). The plugin handlers run
in the keyconnect-api container with a realm admin (the same code `/kc-plugin/api/*` runs after its auth checks).

- A plugin pause is litellm-admin's admin disable: the same row state as a pause made on LiteLLM's own page, the
  deployment's `kc_status` paused on both replicas, routing closed in redis-kc, and reconcile keeps it.
- An admin key revoke takes the user's own revoke path: 401 on both LiteLLM replicas within 60 s, audited, notified.
- A paused account's ongoing conversation moves to another account of the same family (signatures stay valid).
"""

import json

import httpx
import pytest
import redis
from kcstack import REDIS_KC_PORT, wait_until
from test_gateway_pins import pinned_to, turn, upstream
from test_sync_deployments import connect, dep_id, live, reconcile, settled
from test_sync_events import admin_client, full_sync, new_group
from test_sync_keys import _member, _py, models_status, route

PLUGIN = """
import asyncio, json, sys, types, uuid
from sqlalchemy import select
from keyconnect_api.db.models import Account, AppEventRow, AuditEvent
from keyconnect_api.identity import store
from keyconnect_api.routes.plugin import accounts, ops
op, arg = sys.argv[1:3]
who = types.SimpleNamespace(user_id="u-l2-realm-admin")
async def main():
    if op == "pause":
        await accounts._pause_accounts(who, Account.id == uuid.UUID(arg), True)
    elif op == "resume":
        await accounts._pause_accounts(who, Account.id == uuid.UUID(arg), False)
    elif op == "revoke":
        await ops.revoke_key(uuid.UUID(arg), who)
    async with store.sessions()() as s:
        mine = select(AuditEvent).where(AuditEvent.actor == who.user_id)
        audits = [[a.action, a.source, a.object_id] for a in (await s.execute(mine)).scalars()]
        events = [[e.user_id, e.type] for e in (await s.execute(select(AppEventRow))).scalars()]
    print(json.dumps({"audits": audits, "events": events}))
asyncio.run(main())
"""


def plugin(op: str, arg: str) -> dict:
    return json.loads(_py(PLUGIN, op, arg).strip().splitlines()[-1])


@pytest.fixture(scope="module")
def kcadmin(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


@pytest.fixture(scope="module")
def ana(kcadmin, rkc):
    gid = new_group(kcadmin, "platform")
    full_sync()
    return _member(kcadmin, rkc, "ana", gid), gid


def test_plugin_pause_is_the_admin_disable_and_reconcile_keeps_it(ana, litellm_admin, rkc):
    """6.2: "Pause one account" = litellm-admin "Admin disables an account" (X136 a): the same row state."""
    (aid,) = connect(ana)
    out = plugin("pause", aid)
    assert ["account.admin_disable", "LiteLLM plugin", aid] in out["audits"]
    assert [ana[0], "account.changed"] in out["events"]  # the owner sees "Paused by an admin"
    settled(litellm_admin, lambda m: m[dep_id(aid)]["model_info"]["kc_status"] == "paused")
    assert rkc.hget(f"kc:acct:{aid}", "status") == "paused"
    after = reconcile([aid])
    assert after["accounts"][aid] == ["paused", True, False, "admin"]  # same state as a pause on LiteLLM's page
    assert live(litellm_admin)[dep_id(aid)]["model_info"]["kc_status"] == "paused"
    plugin("resume", aid)
    settled(litellm_admin, lambda m: m[dep_id(aid)]["model_info"]["kc_status"] == "active")
    assert reconcile([aid])["accounts"][aid] == ["active", False, False, None]
    assert rkc.hget(f"kc:acct:{aid}", "status") == "active"


def test_admin_key_revoke_is_401_on_both_replicas(kcadmin, rkc, ana):
    """6.9: "Leaked key": the self-revoke path (E332) from the plugin, both replicas within 60 s, owner notified."""
    uid = _member(kcadmin, rkc, "sofia", ana[1])
    created = route("create", uid, "laptop")["body"]
    assert models_status(created["secret"], "a") == 200
    out = plugin("revoke", created["id"])
    assert ["key.revoke", "LiteLLM plugin", created["id"]] in out["audits"]
    assert [uid, "key.revoked"] in out["events"]
    assert wait_until(lambda: models_status(created["secret"], "a") == 401, timeout=60)
    assert wait_until(lambda: models_status(created["secret"], "b") == 401, timeout=60)
    assert route("list", uid)["body"] == []


def test_paused_account_moves_its_conversation_within_the_family(kc, fake):
    """6.15: a paused account (the plugin's pause writes status paused to redis-kc, shown above) gets no new request;
    its ongoing conversation moves to another account of the same family, so thinking signatures stay valid."""
    ben = kc.user("ben", "platform")
    c1 = kc.account("P1", kc.id("ana"), "platform", used_pct=1.0, family="anthropic", provider="anthropic")
    c2 = kc.account("P2", kc.id("cara"), "platform", used_pct=2.0, family="anthropic", provider="anthropic")
    key = kc.key(ben)
    assert turn(key, kc.model, "conv-pause").status_code == 200
    assert upstream(fake) == [c1] and pinned_to(kc, c1) == 1
    kc._hset(f"kc:acct:{c1}", {"status": "paused"})  # what the plugin's pause mirrors (test above)
    r = turn(key, kc.model, "conv-pause")
    assert r.status_code == 200, r.text
    assert upstream(fake) == [c1, c2]  # moved to the other Claude account, never to another family
    assert pinned_to(kc, c1) == 0
