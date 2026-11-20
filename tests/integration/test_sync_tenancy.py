"""L2: a member's shared state follows the synced membership (identity) and an admin delete ends an account's
ties (litellm-admin). WP-sync, tasks 5.22-5.24, 5.31, 5.81, 3.33.

People are Keycloak users with kc-desktop bearers (`test_sharing_api.Person`); gifts come from real asks answered
yes through Caddy. Keys are created by the key route handler in the api container (`test_sync_keys.route`).
Postgres facts (account status, gifts, asks, app events, queue rows) are read in the api container.
"""

import hashlib
import json
import subprocess
import time

import httpx
import pytest
import redis
from kcstack import LITELLM, REDIS_KC_PORT, ROOT, wait_until
from test_sharing_api import Person, account, people
from test_sync_admin import _admin_role
from test_sync_deployments import connect, dep_id, live, reconcile, settled
from test_sync_events import admin_client, full_sync, mirror_group, new_group
from test_sync_keys import _py, models_status, route

FACTS = """
import asyncio, json, sys, uuid
from sqlalchemy import func, select, update
from keyconnect_api.db.models import Account, AppEventRow, Ask, Gift, QueueItem
from keyconnect_api.identity import store
op, arg = sys.argv[1], json.loads(sys.argv[2])
async def main():
    async with store.sessions()() as s:
        if op == "share":
            await s.execute(update(Account).where(Account.id.in_([uuid.UUID(i) for i in arg["accounts"]]))
                            .values(sharing_enabled=True, limit_pct=60))
            await s.commit()
            print("{}")
            return
        if op == "set":  # account columns, e.g. provider_id/family for a second provider
            await s.execute(update(Account).where(Account.id == uuid.UUID(arg["account"])).values(**arg["values"]))
            await s.commit()
            print("{}")
            return
        if op == "due":  # what the accounts runner would refresh / keep alive / poll now (clock offset applied)
            from keyconnect_api.accounts import quota, runner, service as acc
            refresh, keepalive = await runner._due(acc.get())
            polled = [a for a, _ in await quota._pollable(acc.get())]
            print(json.dumps([str(x) for x in [*refresh, *keepalive, *polled]]))
            return
        aids = [uuid.UUID(i) for i in arg.get("accounts", [])]
        users = arg.get("users", [])
        q = select(Account).where(Account.id.in_(aids))
        accounts = {str(a.id): a.status for a in (await s.execute(q)).scalars()}
        gifts = (await s.execute(select(Gift).where(Gift.account_id.in_(aids)))).scalars().all()
        asks = {str(a.id): a.status for a in (await s.execute(select(Ask).where(
            Ask.asker_id.in_(users) | Ask.owner_id.in_(users)))).scalars()}
        events = {}
        for u in users:
            q = select(AppEventRow.type, func.count()).where(AppEventRow.user_id == u).group_by(AppEventRow.type)
            events[u] = dict((await s.execute(q)).all())
        queue = {u: [str(q.account_id or q.gift_id) for q in (await s.execute(  # spare rows left out
            select(QueueItem).where(QueueItem.user_id == u, QueueItem.kind != "spare")
            .order_by(QueueItem.position))).scalars()] for u in users}
        out = {"accounts": accounts, "active_gifts": [str(g.id) for g in gifts if g.status != "ended"],
               "gifts": {str(g.id): g.status for g in gifts}, "asks": asks, "events": events, "queue": queue}
    print(json.dumps(out))
asyncio.run(main())
"""


def facts(op: str = "facts", **arg) -> dict:
    return json.loads(_py(FACTS, op, json.dumps(arg)))


def responses(secret: str, model: str = "kc-none") -> httpx.Response:
    return httpx.post(
        f"{LITELLM['a']}/v1/responses",
        headers={"Authorization": f"Bearer {secret}"},
        json={"model": model, "input": "hi"},
        timeout=60,
    )


def gift(owner: Person, receiver: Person, acct: str, amount: float = 10) -> str:
    """Receiver asks, owner answers yes: one live gift."""
    r = receiver.ask(acct, amount)
    assert r.status_code == 201, r.text
    r = owner.answer(r.json()["ask_id"], amount=amount)
    assert r.status_code == 200, r.text
    return r.json()["gift"]["gift_id"]


def open_ask(asker: Person, acct: str) -> str:
    r = asker.ask(acct)
    assert r.status_code == 201, r.text
    return r.json()["ask_id"]


def key(p: Person, name: str = "laptop") -> str:
    created = route("create", p.id, name)
    assert created["status"] == 200, created
    return created["body"]["secret"]


def queued(rkc: redis.Redis, uid: str) -> list[str]:
    return [i for i in rkc.lrange(f"kc:queue:{uid}", 0, -1) if i != "spare"]


def out_of_group(rkc: redis.Redis, p: Person) -> bool:
    return mirror_group(rkc, p.id)[0] != "one"


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


def team(kca, *names: str) -> tuple[str, dict[str, Person]]:
    gid = new_group(kca, "tenancy")
    full_sync()  # team exists before the first key
    return gid, {p.username.split("-")[1]: p for p in people(kca, gid, *names)}


def test_second_group_suspends_key_pauses_account_ends_gift(kca, rkc):
    """E307 (5.22): admin Ben added to a 2nd group -> key 401 on /v1/responses within 60 s, own account paused
    with 1 owner notification, gift ended."""
    _, t = team(kca, "Ben", "Cid")
    ben, cid = t["ben"], t["cid"]
    role = _admin_role(kca)
    kca.post(f"/users/{ben.id}/role-mappings/realm", json=[role]).raise_for_status()
    try:
        secret = key(ben)
        assert responses(secret).status_code != 401
        acct = account(ben)
        gift(ben, cid, acct)
        assert len(facts(accounts=[acct])["active_gifts"]) == 1
        data = new_group(kca, "tenancy-data")
        kca.put(f"/users/{ben.id}/groups/{data}").raise_for_status()
        assert wait_until(lambda: responses(secret).status_code == 401, timeout=60)
        f = facts(accounts=[acct], users=[ben.id])
        assert f["accounts"] == {acct: "paused"} and f["active_gifts"] == []
        assert f["events"][ben.id].get("accounts.paused") == 1
    finally:
        kca.request("DELETE", f"/users/{ben.id}/role-mappings/realm", json=[role]).raise_for_status()


def test_no_group_clears_pins_queue_and_closes_asks(kca, rkc):
    """E308 (5.23): Ana with a pinned conversation and 2 queue entries (gifts from Ben) leaves her only group ->
    0 pin keys, 0 queue entries, her open asks closed."""
    gid, t = team(kca, "Ana", "Ben")
    ana, ben = t["ana"], t["ben"]
    secret = key(ana)
    b1, b2, b3 = account(ben), account(ben), account(ben)
    gift(ben, ana, b1)
    gift(ben, ana, b2)
    ask = open_ask(ana, b3)
    assert len(facts(users=[ana.id])["queue"][ana.id]) == 2
    assert wait_until(lambda: len(queued(rkc, ana.id)) == 2, timeout=10)
    h = hashlib.sha256(secret.encode()).hexdigest()
    rkc.hset(f"kc:pin:{h}:conv1", mapping={"account_id": b1, "model": "m", "created_ms": int(time.time() * 1000)})
    rkc.zadd(f"kc:acct:{b1}:pins", {f"{h}:conv1": time.time() * 1000})
    kca.delete(f"/users/{ana.id}/groups/{gid}").raise_for_status()
    assert wait_until(lambda: out_of_group(rkc, ana), timeout=10)
    assert wait_until(lambda: list(rkc.scan_iter(f"kc:pin:{h}:*")) == [], timeout=10)
    assert wait_until(lambda: queued(rkc, ana.id) == [], timeout=10)
    f = facts(users=[ana.id])
    assert f["queue"][ana.id] == [] and f["asks"][ask] == "closed"


def test_rejoining_restores_keys_and_keeps_ties_ended(kca, rkc, kc, fake):
    """E309 (5.24): Ana suspended in 0 groups (keys "laptop", "ci", 1 gift ended, 1 ask closed) is added to
    "platform" -> both keys 200 on /v1/responses routed to a platform account; nothing reopens."""
    gid, t = team(kca, "Ana", "Ben")
    ana, ben = t["ana"], t["ben"]
    laptop, ci = key(ana, "laptop"), key(ana, "ci")
    b1, b2 = account(ben), account(ben)
    g = gift(ben, ana, b1)
    ask = open_ask(ana, b2)
    kca.delete(f"/users/{ana.id}/groups/{gid}").raise_for_status()
    assert wait_until(lambda: responses(laptop).status_code == 401, timeout=60)
    f = facts(accounts=[b1, b2], users=[ana.id])
    assert f["gifts"][g] == "ended" and f["asks"][ask] == "closed"
    # a routable "platform" account on the fake provider (WP-gateway's KcWorld shape, the real group id)
    p = kc.account("P", ben.id, "platform")
    rkc.hset(f"kc:acct:{p}", "group", gid)
    rkc.sadd(f"kc:group:{gid}:accounts", p)
    kca.put(f"/users/{ana.id}/groups/{gid}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, ana.id) == ("one", gid), timeout=10)
    try:
        for secret in (laptop, ci):
            assert wait_until(lambda s=secret: responses(s, kc.model).status_code == 200, timeout=60)
        assert {r["body"]["model"] for r in fake.requests()} == {p}
    finally:
        rkc.srem(f"kc:group:{gid}:accounts", p)
    f = facts(accounts=[b1, b2], users=[ana.id])
    assert f["gifts"][g] == "ended" and f["asks"][ask] == "closed" and f["active_gifts"] == []


def test_group_delete_shuts_the_tenant_down(kca, rkc):
    """E316 (5.31): "research" deleted: 3 accounts paused, 0 active gifts, Cid's ask closed, Ana and Ben 1 owner
    notification each, all 3 users' keys 401 within 60 s."""
    gid, t = team(kca, "Ana", "Ben", "Cid")
    ana, ben, cid = t["ana"], t["ben"], t["cid"]
    a1, a2, b1 = account(ana), account(ana), account(ben)
    gift(ana, ben, a1)
    gift(ana, cid, a1)
    gift(ana, ben, a2)
    ask = open_ask(cid, b1)
    secrets = [key(p) for p in (ana, ben, cid)]
    assert len(facts(accounts=[a1, a2, b1])["active_gifts"]) == 3
    kca.delete(f"/groups/{gid}").raise_for_status()
    for s in secrets:
        assert wait_until(lambda s=s: responses(s).status_code == 401, timeout=60)
    f = facts(accounts=[a1, a2, b1], users=[ana.id, ben.id, cid.id])
    assert f["accounts"] == {a1: "paused", a2: "paused", b1: "paused"}
    assert f["active_gifts"] == [] and f["asks"][ask] == "closed"
    assert f["events"][ana.id].get("accounts.paused") == 1 and f["events"][ana.id].get("account.changed") == 2
    assert f["events"][ben.id].get("accounts.paused") == 1
    assert "accounts.paused" not in f["events"][cid.id]


def test_admin_delete_leaves_every_queue_and_stops_polls(kca, rkc, litellm_admin, clock):
    """X139 (5.81): Ana's deployment in the queues of Ben, Cara and Dan (one gift each); admin deletes it ->
    out of all 3 queues, 0 active gifts, nothing due for refresh or usage polls in the next hour, Ana notified.
    Five more connected accounts keep the delete under the 20 % restore threshold."""
    gid, t = team(kca, "Ana", "Ben", "Cara", "Dan")
    ana = t["ana"]
    ids = connect((ana.id, gid), n=6)
    acct = ids[0]
    facts("share", accounts=ids)
    for name in ("ben", "cara", "dan"):
        gift(ana, t[name], acct)
    others = [t[n].id for n in ("ben", "cara", "dan")]
    assert all(len(q) == 1 for q in (facts(users=others)["queue"][u] for u in others))
    litellm_admin["a"].post("/model/delete", json={"id": dep_id(acct)}).raise_for_status()
    settled(litellm_admin, lambda d: dep_id(acct) not in d)
    report = reconcile(ids)
    assert report["accounts"][acct][0] == "removed"
    f = facts(accounts=[acct], users=[ana.id, *others])
    assert all(f["queue"][u] == [] for u in others) and f["active_gifts"] == []
    assert wait_until(lambda: all(queued(rkc, u) == [] for u in others), timeout=10)
    assert f["events"][ana.id].get("account.changed", 0) >= 1
    clock.advance(3600)
    assert acct not in facts("due")
    assert all(dep_id(i) in live(litellm_admin) for i in ids[1:])


def test_two_groups_block_both_keys_and_one_group_unblocks_them(kca, litellm_admin):
    """E136 (3.33): Ben in "platform" with 2 keys and 1 gift received; added to "research" -> both keys
    `blocked` in LiteLLM; removed from "research" -> both unblocked; the gift stays ended."""
    _, t = team(kca, "Ben", "Cid")
    ben, cid = t["ben"], t["cid"]
    secrets = [key(ben, "laptop"), key(ben, "ci")]
    acct = account(cid)
    gift(cid, ben, acct)
    assert len(facts(accounts=[acct])["active_gifts"]) == 1

    def blocked() -> list[bool]:
        infos = [litellm_admin["a"].get("/key/info", params={"key": s}).json()["info"] for s in secrets]
        return [bool(i.get("blocked")) for i in infos]

    assert blocked() == [False, False]
    research = new_group(kca, "tenancy-research")
    kca.put(f"/users/{ben.id}/groups/{research}").raise_for_status()
    assert wait_until(lambda: blocked() == [True, True], timeout=60)
    kca.delete(f"/users/{ben.id}/groups/{research}").raise_for_status()
    assert wait_until(lambda: blocked() == [False, False], timeout=60)
    assert facts(accounts=[acct])["active_gifts"] == []


@pytest.fixture
def slow_litellm(stack):
    """The `litellm-fault` proxy of `tests/integration/accounts_compose.yaml` in front of LiteLLM's management API."""
    from test_accounts_logins import COMPOSE_A

    p = subprocess.run(
        [*COMPOSE_A, "port", "litellm-fault", "4000"], check=False, cwd=ROOT, capture_output=True, text=True
    )
    if p.returncode != 0 or not p.stdout.strip():
        pytest.skip("litellm-fault not running: start the stack with tests/integration/accounts_compose.yaml")
    c = httpx.Client(base_url=f"http://{p.stdout.strip().splitlines()[0]}", timeout=30)
    c.post("/_fault/reset").raise_for_status()
    yield c
    c.post("/_fault/reset")
    c.close()


def test_second_group_with_slow_litellm_api_rejects_the_key_within_60s(kca, rkc, slow_litellm):
    """X305 (5.98): LiteLLM's management API delayed 30 s; Ben added to a second group -> his key is 401 on every
    LiteLLM replica within 60 s of the event."""
    _, t = team(kca, "Ben")
    ben = t["ben"]
    secret = key(ben)
    assert models_status(secret, "a") == 200 and models_status(secret, "b") == 200
    slow_litellm.post("/_fault/delay", json={"seconds": 30}).raise_for_status()
    research = new_group(kca, "tenancy-slow")
    kca.put(f"/users/{ben.id}/groups/{research}").raise_for_status()
    start = time.monotonic()
    assert wait_until(lambda: models_status(secret, "a") == 401 and models_status(secret, "b") == 401, timeout=60)
    assert time.monotonic() - start <= 60
    assert any(c["path"].startswith("/key/") for c in slow_litellm.get("/_fault/calls").json())  # went via the proxy
