"""L2: account deployments on the real LiteLLM (litellm-admin): kc_* metadata, admin disable through `kc_status`,
admin delete detection (recreated, paused by an admin), `/model/info` failure, foreign deployments.

KeyConnect's side runs in the keyconnect-api container (`compose exec`): a "connect" writes the account row, an
encrypted credential and the logged `/model/new` exactly like the connect flow (no provider round trip); the
reconcile is `identity.service.get().reconcile()` (the 5-minute pass). Admin edits go to LiteLLM directly with
the master key, outside KeyConnect's write log. Accounts are created with no keep-alive (no provider calls).
"""

import json

import httpx
import pytest
import redis
from kcstack import FAKE_INTERNAL, LITELLM, REDIS_KC_PORT, wait_until
from test_sync_events import admin_client, full_sync, new_group
from test_sync_keys import _member, _py, route

CONNECT = """
import asyncio, json, sys, uuid
from datetime import UTC, datetime, timedelta
from keyconnect_api.accounts import definitions, deployments as dep, service as acc_service, store as acc_store
from keyconnect_api.db.models import Account, AccountCredential
from keyconnect_api.identity import service, store
from keyconnect_api.litellm_admin import deployments as rec
from keyconnect_api.litellm_admin.client import LiteLLMError
owner, group, n_models, n, fail = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5] == "1"
async def main():
    ring, ll = acc_service.get().ring, service.get().ll
    d = definitions.shipped()["claude"]
    out = []
    async with store.sessions()() as s:
        for i in range(n):
            aid = uuid.uuid4()
            a = Account(id=aid, owner_id=owner, group_id=group, provider_id="claude", provider_version=d.version,
                        family=d.family, plan=d.plan, label="Claude Max", provider_account_id=f"l2-{aid.hex}",
                        deployment_id=dep.deployment_id(str(aid)), models=[f"claude-m{j}" for j in range(n_models)])
            blob, kid = ring.seal_json({"access": "sk-ant-l2-fake", "refresh": "r"})
            cred = AccountCredential(account_id=aid, ciphertext=blob, key_id=kid, deployment_synced=True,
                                     access_expires_at=datetime.now(UTC) + timedelta(days=30), next_refresh_at=None)
            s.add(a)
            await s.flush()
            s.add(cred)
            await s.flush()
            body = dep.new_body(d, "sk-ant-l2-fake", rec.desired_info(a, cred))
            if fail:
                real = ll.call
                async def boom(*a, **k):
                    raise LiteLLMError(500, "injected")
                ll.call = boom
                try:
                    await dep.create(s, ll, a.deployment_id, body)
                except LiteLLMError:
                    pass
                ll.call = real
            else:
                await dep.create(s, ll, a.deployment_id, body)
            await s.commit()
            await acc_store.mirror(service.get().redis, a, cred)
            out.append(str(aid))
    print(json.dumps(out))
asyncio.run(main())
"""

RECONCILE = """
import asyncio, json, sys, uuid
from sqlalchemy import select, update
from keyconnect_api.db.models import Account, AccountCredential, AuditEvent, LitellmWriteLog, OperatorAlert
from keyconnect_api.identity import service, store
from keyconnect_api.litellm_admin.client import LiteLLMError
mode, ids = sys.argv[1], json.loads(sys.argv[2])
async def main():
    sync = service.get()
    if mode == "isolate":  # earlier tests' accounts on this slot must not count in the 20 % rule
        async with store.sessions()() as s:
            await s.execute(update(Account).where(Account.id.notin_([uuid.UUID(i) for i in ids]))
                            .values(status="disconnected"))
            await s.commit()
        print("{}")
        return
    if mode == "model_info_500":
        async def boom(*a, **k):
            raise LiteLLMError(500, "injected /model/info")
        sync.ll.list_models = boom
    await sync.reconcile()
    from keyconnect_api.sharing import hooks
    await hooks.drain()  # after-commit mirror writes finish before this process exits
    async with store.sessions()() as s:
        q = select(Account).where(Account.id.in_([uuid.UUID(i) for i in ids]))
        accs = {str(a.id): [a.status, a.admin_disabled, a.admin_removed, a.paused_by]
                for a in (await s.execute(q)).scalars()}
        creds = {str(c.account_id): [str(c.last_refresh_at), c.refresh_failures]
                 for c in (await s.execute(select(AccountCredential).where(
                     AccountCredential.account_id.in_([uuid.UUID(i) for i in ids])))).scalars()}
        news = {i: len((await s.execute(select(LitellmWriteLog).where(
                    LitellmWriteLog.object_id == f"kc-acct-{i}", LitellmWriteLog.op == "new"))).scalars().all())
                for i in ids}
        q = select(OperatorAlert).where(OperatorAlert.resolved_at.is_(None))
        alerts = [a.incident for a in (await s.execute(q)).scalars()]
        audits = [[a.action, a.object_id] for a in (await s.execute(select(AuditEvent))).scalars()]
    print(json.dumps({"accounts": accs, "creds": creds, "news": news, "alerts": alerts, "audits": audits}))
asyncio.run(main())
"""


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


@pytest.fixture(scope="module")
def ana(kc, rkc):
    gid = new_group(kc, "platform")
    full_sync()
    return _member(kc, rkc, "ana", gid), gid


def connect(ana, n=1, n_models=1, fail=False) -> list[str]:
    uid, gid = ana
    return json.loads(_py(CONNECT, uid, gid, str(n_models), str(n), "1" if fail else "0"))


def reconcile(ids, mode="run") -> dict:
    return json.loads(_py(RECONCILE, mode, json.dumps(ids)))


def dep_id(aid: str) -> str:
    return f"kc-acct-{aid}"


def live(litellm_admin, replica: str = "a") -> dict[str, dict]:
    data = litellm_admin[replica].get("/v2/model/info", params={"size": 1000}).json()["data"]
    return {d["model_info"]["id"]: d for d in data}


def settled(litellm_admin, check) -> None:
    """Both replicas show the admin's change (the api's `litellm` name reaches either; replicas sync from the DB)."""
    assert wait_until(lambda: all(check(live(litellm_admin, r)) for r in ("a", "b")), timeout=90)


def admin_edit(litellm_admin, aid: str, **fields) -> None:
    """What an admin does on the admin site: a `/model/update` with the master key (not in the write log)."""
    litellm_admin["a"].post(
        "/model/update", json={"model_info": {"id": dep_id(aid), **fields}, "litellm_params": {}}
    ).raise_for_status()


def test_connected_account_is_one_wildcard_deployment_with_kc_fields(ana, litellm_admin):
    """X134 (5.76): 30 allowed models -> 1 deployment with that kc_account, `anthropic/*`, 7 kc_* fields."""
    (aid,) = connect(ana, n_models=30)
    mine = [d for d in live(litellm_admin).values() if d["model_info"].get("kc_account") == aid]
    assert len(mine) == 1
    d = mine[0]
    assert d["model_name"] == "anthropic/*"
    info = d["model_info"]
    for f in ("kc_account", "kc_owner", "kc_group", "kc_plan", "kc_token_expires", "kc_status", "kc_models"):
        assert f in info, f
    assert len(info["kc_models"]) == 30 and info["kc_owner"] == ana[0] and info["kc_group"] == ana[1]


@pytest.mark.parametrize("typed_paused_by", [False, True], ids=["a-kc_status", "b-typed-paused_by"])
def test_admin_pause_outside_write_log_is_admin_disable(ana, litellm_admin, rkc, typed_paused_by):
    """X136 (a), (b) (5.78): admin_disabled set, routing stops (redis-kc copy paused); not re-enabled."""
    (aid,) = connect(ana)
    extra = {"kc_paused_by": "keyconnect"} if typed_paused_by else {}
    admin_edit(litellm_admin, aid, kc_status="paused", **extra)
    settled(litellm_admin, lambda m: m[dep_id(aid)]["model_info"]["kc_status"] == "paused")
    out = reconcile([aid])
    assert out["accounts"][aid] == ["paused", True, False, "admin"]
    assert rkc.hget(f"kc:acct:{aid}", "status") == "paused"
    reconcile([aid])
    assert live(litellm_admin)[dep_id(aid)]["model_info"]["kc_status"] == "paused"


def test_keyconnect_own_logged_pause_is_not_admin_disable(ana, litellm_admin, rkc):
    """X136 (c) (5.78): KeyConnect pauses (owner left every group), writes it logged; not admin_disabled."""
    (aid,) = connect(ana)
    _py(
        """
import asyncio, sys
from keyconnect_api.identity import service, store, tenancy
async def main():
    async with store.sessions()() as s:
        await tenancy.pause_owned(s, sys.argv[1])
        await s.commit()
asyncio.run(main())
print("ok")
""",
        ana[0],
    )
    out = reconcile([aid])  # writes kc_status paused + kc_paused_by keyconnect through the write log
    assert out["accounts"][aid] == ["paused", False, False, "keyconnect"]
    settled(
        litellm_admin,
        lambda m: (
            (m[dep_id(aid)]["model_info"]["kc_status"], m[dep_id(aid)]["model_info"].get("kc_paused_by"))
            == ("paused", "keyconnect")
        ),
    )
    out = reconcile([aid])
    assert out["accounts"][aid][1] is False


def test_two_of_ten_vanish_are_paused_by_an_admin_failed_creation_retried(ana, litellm_admin, rkc):
    """X137 (5.79), never-sign-users-out D7: (a) 2 of 10 deleted -> recreated paused by an admin, never removed, no
    alert, the login kept; (b) 11th /model/new 500 -> recreated. Later reconciles keep them paused and create nothing
    more."""
    ids = connect(ana, n=10)
    (failed,) = connect(ana, fail=True)
    reconcile([*ids, failed], mode="isolate")
    alerts_before = set(reconcile([*ids, failed])["alerts"])  # (b) is already recreated here
    settled(litellm_admin, lambda m: dep_id(failed) in m)
    for aid in ids[:2]:
        litellm_admin["a"].post("/model/delete", json={"id": dep_id(aid)}).raise_for_status()
    settled(litellm_admin, lambda m: all(dep_id(a) not in m for a in ids[:2]))
    out = reconcile([*ids, failed])
    for aid in ids[:2]:
        assert out["accounts"][aid] == ["paused", True, False, "admin"]
        assert rkc.hget(f"kc:acct:{aid}", "status") == "paused"
    assert all(out["accounts"][a][2] is False for a in [*ids[2:], failed])
    assert not {a for a in set(out["alerts"]) - alerts_before if a == "deployments_vanished"}
    settled(litellm_admin, lambda m: all(dep_id(a) in m for a in ids[:2]))
    news = out["news"]
    out2 = reconcile([*ids, failed])
    out3 = reconcile([*ids, failed])
    for aid in ids[:2]:
        assert out3["news"][aid] == news[aid] == 2  # the connect and the one recreation
        assert out3["creds"][aid] == out["creds"][aid] == out2["creds"][aid]
        assert out3["accounts"][aid][:2] == ["paused", True]


def test_model_info_500_marks_nothing_removed(ana, litellm_admin):
    """X138 (5.80): `/model/info` 500 during reconcile -> 0 removed, 0 recreated, failure logged."""
    ids = connect(ana, n=3)
    reconcile(ids)
    for aid in ids:
        litellm_admin["a"].post("/model/delete", json={"id": dep_id(aid)}).raise_for_status()
    settled(litellm_admin, lambda m: all(dep_id(a) not in m for a in ids))
    out = reconcile(ids, mode="model_info_500")
    assert all(v[0] == "active" and v[2] is False for v in out["accounts"].values())
    assert all(out["news"][a] == 1 for a in ids)


def test_foreign_team_and_deployment_are_disabled(ana, kc, rkc, litellm_admin, fake):
    """X140 (5.82): admin-made team + `anthropic/*` deployment -> both disabled, 2 audits, alert, 0 routed."""
    t = litellm_admin["a"].post("/team/new", json={"team_alias": "rogue"}).json()["team_id"]
    r = litellm_admin["a"].post(
        "/model/new",
        json={
            "model_name": "anthropic/*",
            "litellm_params": {"model": "openai/*", "api_base": FAKE_INTERNAL, "api_key": "fake"},
            "model_info": {"id": "rogue-dep"},
        },
    )
    r.raise_for_status()
    try:
        settled(litellm_admin, lambda m: "rogue-dep" in m)
        out = reconcile([])
        settled(litellm_admin, lambda m: m["rogue-dep"]["model_info"]["kc_status"] == "disabled")
        team = litellm_admin["a"].get("/team/info", params={"team_id": t}).json()
        assert (team.get("team_info") or team).get("blocked") is True
        actions = {(a, o) for a, o in out["audits"]}
        assert ("deployment.foreign_disable", "rogue-dep") in actions
        assert any(o == t for a, o in actions)
        assert "foreign_deployment:rogue-dep" in out["alerts"]
        uid = _member(kc, rkc, "ben", new_group(kc, "empty"))
        full_sync()
        secret = route("create", uid, "laptop")["body"]["secret"]
        for _ in range(3):
            httpx.post(
                f"{LITELLM['a']}/v1/chat/completions",
                headers={"Authorization": f"Bearer {secret}"},
                json={"model": "anthropic/claude-sonnet-4-5", "messages": [{"role": "user", "content": "hi"}]},
                timeout=30,
            )
        assert fake.requests() == []
    finally:
        litellm_admin["a"].post("/model/delete", json={"id": "rogue-dep"})


def test_hand_edited_timeout_is_set_back(ana, litellm_admin):
    """Design D28 / litellm-admin "Route settings written into account deployments": a hand `/model/update` of
    `timeout` is restored by the reconcile pass (`deployment.restore_params`). Not run before the 7.1 gate."""
    (aid,) = connect(ana)
    litellm_admin["a"].post(
        "/model/update", json={"model_info": {"id": dep_id(aid)}, "litellm_params": {"timeout": 45}}
    ).raise_for_status()
    settled(litellm_admin, lambda m: m[dep_id(aid)]["litellm_params"].get("timeout") == 45)
    out = reconcile([aid])
    assert ["deployment.restore_params", str(aid)] in out["audits"]
    settled(litellm_admin, lambda m: m[dep_id(aid)]["litellm_params"].get("timeout") in (None, 600))
