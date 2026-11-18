"""L2: sharing (share-requests) through Caddy with real kc-desktop bearers. WP-sharing.

People are Keycloak users in a fresh group (mirrored by the SPI); accounts are `accounts` rows written in the
keyconnect-api container (WP-accounts' connect flow is covered by its own tests). State and audit rows are
read back in the container. Notifications are counted with the owner's `/api/app/events?since=0` page.
"""

import json
import os
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from kcstack import COMPOSE, PROXY, ROOT, wait_until
from test_sync_events import admin_client, full_sync, new_group
from test_websec_bff import Browser, desktop_token

APP = {"X-KeyConnect-App": "1.0.0"}

PY = """
import asyncio, json, sys, uuid
from datetime import UTC, datetime
from sqlalchemy import select
from keyconnect_api.db.models import Account, Ask, AuditEvent, Gift
from keyconnect_api.identity import store
from keyconnect_api.sharing import apply_bounds, hooks
op, arg = sys.argv[1], json.loads(sys.argv[2])
async def main():
    async with store.sessions()() as s:
        if op == "account":
            aid = uuid.UUID(arg["id"]) if "id" in arg else uuid.uuid4()
            s.add(Account(id=aid, owner_id=arg["owner"], group_id=arg["group"], provider_id="claude",
                provider_version=1, family="anthropic", plan="subscription_window", label=arg.get("label", "Claude"),
                provider_account_id=f"l2-{aid.hex[:8]}", status=arg.get("status", "active"),
                limit_pct=arg.get("limit_pct", 60), sharing_enabled=arg.get("sharing", True),
                deployment_id=arg.get("deployment_id", f"dep-l2-{aid.hex[:12]}"),
                connected_at=datetime.now(UTC)))
            await s.commit()
            out = str(aid)
        elif op == "accounts":
            out = []
            for i in range(arg["n"]):
                aid = uuid.uuid4()
                s.add(Account(id=aid, owner_id=arg["owner"], group_id=arg["group"], provider_id="claude",
                    provider_version=1, family="anthropic", plan="subscription_window", label=f"Race {i}",
                    provider_account_id=f"l2-{aid.hex[:8]}", limit_pct=60, sharing_enabled=True,
                    deployment_id=f"dep-l2-{aid.hex[:12]}", connected_at=datetime.now(UTC)))
                out.append(str(aid))
            await s.commit()
        elif op == "gifts":
            from keyconnect_api.db.models import QueueItem
            ids = [uuid.UUID(x) for x in arg["accounts"]]
            rows = (await s.execute(select(Account.id, Account.status, Gift.id, Gift.status)
                .join(Gift, Gift.account_id == Account.id).where(Account.id.in_(ids)))).all()
            queued = (await s.execute(select(QueueItem.gift_id).where(QueueItem.gift_id.is_not(None)))).scalars()
            out = {"gifts": [list(map(str, r)) for r in rows], "queued": [str(g) for g in queued]}
        elif op == "clamp":
            out = await apply_bounds(s, arg["group"])
            await s.commit()
            await hooks.settle(s)
        else:
            aid = uuid.UUID(arg["account"])
            a = await s.get(Account, aid)
            gifts = (await s.execute(select(Gift).where(Gift.account_id == aid))).scalars()
            asks = (await s.execute(select(Ask).where(Ask.account_id == aid))).scalars()
            audit = (await s.execute(select(AuditEvent).where(AuditEvent.group_id == a.group_id)
                .order_by(AuditEvent.id))).scalars()
            out = {
                "limit_pct": a.limit_pct,
                "gifts": [{"id": str(g.id), "amount": float(g.amount), "status": g.status} for g in gifts],
                "asks": [{"id": str(x.id), "status": x.status} for x in asks],
                "audit": [{"id": e.id, "actor": e.actor, "action": e.action, "object_type": e.object_type,
                    "object_id": e.object_id, "before": e.before, "after": e.after, "source": e.source}
                    for e in audit],
            }
    print(json.dumps(out))
asyncio.run(main())
"""


def _py(op: str, **arg) -> object:
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", PY, op, json.dumps(arg)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def state(account: str) -> dict:
    out = _py("state", account=account)
    assert isinstance(out, dict)
    return out


class Person:
    """A Keycloak user in the group with a kc-desktop bearer; `base` picks the api replica (default Caddy)."""

    def __init__(self, kc: httpx.Client, group: str, name: str):
        self.username, self.password = f"sh-{name.lower()}-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
        r = kc.post(
            "/users",
            json={
                "username": self.username,
                "enabled": True,
                "email": f"{self.username}@sharing.invalid",
                "emailVerified": True,
                "firstName": name,
                "lastName": "Sharing",
                "credentials": [{"type": "password", "value": self.password, "temporary": False}],
            },
        )
        r.raise_for_status()
        self.id = r.headers["Location"].rsplit("/", 1)[1]
        self.group = group
        kc.put(f"/users/{self.id}/groups/{group}").raise_for_status()
        self.token = desktop_token({"username": self.username, "password": self.password})
        self.h = {**APP, "Authorization": f"Bearer {self.token}"}

    def req(self, method: str, path: str, base: str = PROXY, **kw) -> httpx.Response:
        return httpx.request(method, f"{base}{path}", headers=self.h, timeout=30, **kw)

    def in_group(self) -> bool:
        r = self.req("GET", "/api/app/me")
        me = r.json() if r.status_code == 200 else {}
        return me.get("group_state") == "one" and (me.get("group") or {}).get("id") == self.group

    def events(self, type_: str | None = None) -> list[dict]:
        r = self.req("GET", "/api/app/events", params={"since": 0})
        assert r.status_code == 200, r.text
        return [e for e in r.json()["events"] if type_ is None or e["type"] == type_]

    def ask(self, account: str, amount: float = 10, base: str = PROXY) -> httpx.Response:
        return self.req("POST", "/api/app/asks", base, json={"account_id": account, "amount": amount})

    def answer(self, ask_id: str, answer: str = "yes", base: str = PROXY, **kw) -> httpx.Response:
        return self.req("POST", f"/api/app/asks/{ask_id}/answer", base, json={"answer": answer, **kw})


def people(kc: httpx.Client, group: str, *names: str) -> list[Person]:
    out = [Person(kc, group, n) for n in names]
    if not wait_until(lambda: all(p.in_group() for p in out), timeout=20):
        full_sync()
        assert wait_until(lambda: all(p.in_group() for p in out), timeout=20), "membership not mirrored"
    return out


def account(owner: Person, **kw) -> str:
    aid = _py("account", owner=owner.id, group=owner.group, **kw)
    assert isinstance(aid, str)
    return aid


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def team(kc):
    """Ana, Ben, Kenji (owners) and Priya, Tomás (askers) in one group."""
    gid = new_group(kc, "sharing")
    return {p.username.split("-")[1]: p for p in people(kc, gid, "Ana", "Ben", "Kenji", "Priya", "Tomas")}


@pytest.fixture(scope="module")
def outsider(kc):
    return people(kc, new_group(kc, "sharing-x"), "Olga")[0]


def test_asks_stay_inside_the_group(team, outsider):
    """E279 (8.9): an account of another group and an unknown id are both rejected; 0 SSE events to owners."""
    foreign = account(outsider)
    priya = team["priya"]
    for target in (foreign, str(uuid.uuid4())):
        r = priya.ask(target)
        assert r.status_code == 404, r.text
        assert r.json()["error"]["type"] == "keyconnect_not_found"
    assert outsider.events() == []
    assert state(foreign)["asks"] == []


def test_ask_to_refresh_failing_account(team):
    """X232 (8.46): "Not available right now"; 0 notifications to Kenji."""
    kenji, priya = team["kenji"], team["priya"]
    acct = account(kenji, status="refresh_failing")
    before = len(kenji.events("ask.received"))
    r = priya.ask(acct)
    assert r.status_code == 409 and r.json()["error"]["message"] == "Not available right now", r.text
    assert len(kenji.events("ask.received")) == before
    assert state(acct)["asks"] == []


def test_parallel_duplicate_ask(team):
    """X217 (8.42): the same ask twice at once: exactly 1 open ask; Kenji gets 1 notification."""
    kenji, priya = team["kenji"], team["priya"]
    acct = account(kenji)
    with ThreadPoolExecutor(2) as ex:
        codes = sorted(r.status_code for r in ex.map(lambda _: priya.ask(acct), range(2)))
    assert codes == [201, 409]
    assert [a["status"] for a in state(acct)["asks"]] == ["open"]
    assert [e["data"]["account_id"] for e in kenji.events("ask.received")].count(acct) == 1


def test_expired_ask_answer_is_rejected(team, clock):
    """X219 (8.44): the ask expired (7 d) after the notification was shown; "Yes, give 20%" is rejected,
    no gift, no gift-creation audit row."""
    ana, tomas = team["ana"], team["tomas"]
    acct = account(ana)
    ask = tomas.ask(acct, 20)
    assert ask.status_code == 201, ask.text
    shown = [e for e in ana.events("ask.received") if e["data"]["ask_id"] == ask.json()["ask_id"]]
    assert shown and shown[0]["data"]["actions"][0]["label"] == "Yes, give 20%"
    clock.advance(7 * 86400 + 60)
    r = ana.answer(ask.json()["ask_id"], amount=20)
    assert r.status_code == 409 and r.json()["error"]["type"] == "keyconnect_conflict", r.text
    st = state(acct)
    assert st["gifts"] == [] and [a["status"] for a in st["asks"]] == ["expired"]
    assert not [e for e in st["audit"] if e["action"] == "gift.create"]


def test_sharing_actions_are_desktop_only(team):
    """E295 (8.25): Ben's browser session (cookie + CSRF) posts the answer/gift/reorder actions on /api/web/*:
    none returns 2xx; no gift; queue unchanged."""
    ben, priya = team["ben"], team["priya"]
    acct = account(ben)
    ask = priya.ask(acct, 10).json()["ask_id"]
    queue = priya.req("GET", "/api/app/queue").json()
    b = Browser()
    b.sign_in(ben.username, ben.password)
    h = {"X-CSRF-Token": b.csrf()}
    for method, path, body in (
        ("POST", f"/api/web/asks/{ask}/answer", {"answer": "yes"}),
        ("POST", "/api/web/gifts", {"account_id": acct, "receiver_id": priya.id, "amount": 10}),
        ("PUT", "/api/web/queue", queue),
        ("PUT", f"/api/web/accounts/{acct}/sharing", {"sharing_enabled": True, "limit_pct": 80}),
    ):
        r = b.request(method, path, json=body, headers=h)
        assert not 200 <= r.status_code < 300, (path, r.status_code)
    st = state(acct)
    assert st["gifts"] == [] and [a["status"] for a in st["asks"]] == ["open"]
    assert priya.req("GET", "/api/app/queue").json() == queue


def test_gifts_are_audited(team, kc):
    """E299 (8.29): "No thanks" and a bound clamp 20% -> 15%: 2 audit rows with who, what, before, after, source."""
    ana, ben, priya = team["ana"], team["ben"], team["priya"]
    acct = account(ana)
    no = ben.ask(acct, 10).json()["ask_id"]
    yes = priya.ask(acct, 20).json()["ask_id"]
    assert ana.answer(yes, amount=20).status_code == 200
    start = max(e["id"] for e in state(acct)["audit"])
    assert ana.answer(no, "no").status_code == 200
    gid = ana.group
    name = kc.get(f"/groups/{gid}").json()["name"]
    try:
        attrs = {"keyconnect.sharing": [json.dumps({"biggestGift": 15})]}
        kc.put(f"/groups/{gid}", json={"name": name, "attributes": attrs}).raise_for_status()
        full_sync()
        assert _py("clamp", group=gid) >= 1  # WP-sync calls apply_bounds after storing new rules (5.14)
        rows = [e for e in state(acct)["audit"] if e["id"] > start]
    finally:
        kc.put(f"/groups/{gid}", json={"name": name, "attributes": {}}).raise_for_status()
        full_sync()
    assert [(e["action"], e["object_type"]) for e in rows] == [("ask.answer", "ask"), ("gift.change", "gift")]
    no_row, clamp_row = rows
    assert no_row["actor"] == ana.id and no_row["object_id"] == no and no_row["source"] == "app"
    assert no_row["before"]["status"] == "open" and no_row["after"]["status"] == "no"
    assert float(clamp_row["before"]["amount"]) == 20 and float(clamp_row["after"]["amount"]) == 15
    assert clamp_row["actor"] and clamp_row["source"]
    assert [g["amount"] for g in state(acct)["gifts"]] == [15]


API2_PORT = int(os.environ.get("KC_PORT_API", "18000")) + 9


@pytest.fixture(scope="module")
def api2(stack):
    """A second keyconnect-api replica (same image, env and network) on 127.0.0.1:<api port + 9>."""
    name = f"{os.environ.get('COMPOSE_PROJECT_NAME', 'keyconnect')}-api2-l2"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
    subprocess.run(
        [*COMPOSE, "run", "-d", "--no-deps", "--name", name, "-p", f"127.0.0.1:{API2_PORT}:8000", "keyconnect-api"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    base = f"http://127.0.0.1:{API2_PORT}"

    def up() -> bool:
        try:
            return httpx.get(f"{base}/healthz", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    assert wait_until(up, timeout=60), "second api replica did not start"
    yield base
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


def test_approvals_are_checked_transactionally(kc, team, api2):
    """X215 (8.40): room left 45%; 10 approvals of 10% across 2 api replicas at once: exactly 4 succeed,
    room left 5%, gifts total <= limit."""
    ana = team["ana"]
    askers = people(kc, ana.group, *[f"Asker{i}" for i in range(10)])
    acct = account(ana, limit_pct=45)
    asks = []
    for p in askers:
        r = p.ask(acct, 10)
        assert r.status_code == 201, r.text
        asks.append(r.json()["ask_id"])
    bases = [PROXY, api2] * 5
    t0 = time.monotonic()
    with ThreadPoolExecutor(10) as ex:
        codes = list(ex.map(lambda i: ana.answer(asks[i], amount=10, base=bases[i]).status_code, range(10)))
    assert time.monotonic() - t0 < 30
    assert sorted(codes) == [200] * 4 + [409] * 6, codes
    st = state(acct)
    live = [g["amount"] for g in st["gifts"] if g["status"] != "ended"]
    assert live == [10] * 4 and sum(live) <= st["limit_pct"]
    incoming = ana.req("GET", "/api/app/asks").json()["incoming"]
    left = {float(a["max_give"]) for a in incoming if a["account_id"] == acct and a["status"] == "open"}
    assert left == {5.0}


@pytest.mark.xfail(
    strict=True,
    reason="WP-accounts: disconnect ends gifts in Postgres but does not call sharing.account_gone, so the "
    "redis-kc mirror keeps the gift in the receiver's queue (kc:queue, kc:gift) and nobody is told",
)
def test_yes_racing_disconnect_never_leaves_a_live_gift(team):
    """X216 (8.41): the owner's Yes and the account's disconnect issued together, 100 iterations: never a live
    gift on a disconnected account; either the Yes is rejected or the gift ended and is out of every queue."""
    import redis
    from kcstack import REDIS_KC_PORT

    ben, tomas = team["ben"], team["tomas"]
    accts = _py("accounts", owner=ben.id, group=ben.group, n=100)
    assert isinstance(accts, list)
    rkc = redis.Redis(port=REDIS_KC_PORT, decode_responses=True)
    outcomes = []
    with ThreadPoolExecutor(2) as ex:
        for acct in accts:
            for p in (ben, tomas):  # 300 calls in a row: stay under the per-user API rate limit
                rkc.delete(f"kc:api:rate:api:{p.id}:cur")
            ask = tomas.ask(acct, 10)
            assert ask.status_code == 201, ask.text
            yes = ex.submit(ben.answer, ask.json()["ask_id"], amount=10)
            gone = ex.submit(ben.req, "DELETE", f"/api/app/accounts/{acct}")
            assert gone.result().status_code == 204, gone.result().text
            outcomes.append(yes.result().status_code)
    assert set(outcomes) <= {200, 409}, outcomes
    st = _py("gifts", accounts=accts)
    assert isinstance(st, dict)
    assert [g for g in st["gifts"] if g[1] != "disconnected" or g[3] != "ended"] == []
    gift_ids = {g[2] for g in st["gifts"]}
    assert gift_ids.isdisjoint(st["queued"])
    assert not [i for i in rkc.lrange(f"kc:queue:{tomas.id}", 0, -1) if i[5:] in gift_ids]
    assert not [g for g in gift_ids if rkc.exists(f"kc:gift:{g}")]
    assert not [i for i in tomas.req("GET", "/api/app/queue").json()["items"] if i["gift_id"] in gift_ids]
