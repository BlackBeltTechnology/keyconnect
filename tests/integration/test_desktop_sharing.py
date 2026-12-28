"""WP-desktop L2: the signed-in app (`l2_driver`) against WP-sharing's routes: ask limits and messages, answers
racing for the room, the queue, asking again after "No thanks" (tasks 12.24, 12.25, 12.45, 12.46, 12.59, 12.70,
12.71, 12.72).

People are Keycloak users in a fresh group (WP-sharing's `people`); the person under test uses the app (signed in
through the browser), the others call the API with their own kc-desktop bearer. Accounts are WP-sharing's `accounts`
rows (plus a KcWorld deployment where a request must be served).
"""

import uuid

import httpx
import kcmembership as members
import pytest
from desktop_kit import CaptureProxy, Driver, build_driver, sign_in
from kcfixtures import KcWorld
from kcstack import wait_until
from test_accounts_logins import fo  # noqa: F401  (fixture of deepseek_at_fake)
from test_desktop_accounts import deepseek_at_fake  # noqa: F401  (fixture)
from test_sharing_api import Person, _py, account, people
from test_sync_events import admin_client, new_group


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    build_driver()
    return admin_client(stack)


@pytest.fixture
def server():
    s = CaptureProxy()
    yield s
    s.down()


@pytest.fixture
def apps(server):
    """`open_app(person)`: a signed-in app for that person."""
    opened: list[Driver] = []

    def open_app(p: Person) -> Driver:
        d = Driver()
        opened.append(d)
        assert sign_in(d, server, (p.id, p.username, p.password))["answer"] == {"ok": True}
        return d

    yield open_app
    for d in opened:
        d.close()


def call(app: Driver, method: str, path: str, body: object = None) -> dict:
    return app.send("call", method=method, path=path, body=body)


def ask(app: Driver, account_id: str, amount: float = 10, message: str | None = None) -> dict:
    return call(app, "POST", "/api/app/asks", {"account_id": account_id, "amount": amount, "message": message})


def open_outgoing(app: Driver) -> list[dict]:
    return [a for a in call(app, "GET", "/api/app/asks")["body"]["outgoing"] if a["status"] == "open"]


def test_five_open_asks(keycloak, apps):
    """12.24 (E463) / 12.70 (X411): Ana sends 5 asks; a 6th, sent straight to `/api/app/*`, is refused with "You have
    5 open asks. Wait for an answer first", the open count stays 5 and the owner gets no notification; once one is
    answered she can ask again."""
    ana, ben = people(keycloak, new_group(keycloak, "dsk"), "Ana", "Ben")
    accts = _py("accounts", owner=ben.id, group=ben.group, n=6)
    assert isinstance(accts, list)
    app = apps(ana)
    sent = [ask(app, a) for a in accts[:5]]
    assert all(r.get("ok") for r in sent), sent
    received = len(ben.events("ask.received"))
    sixth = ask(app, accts[5])
    assert sixth["error"] == "http" and sixth["status"] == 409, sixth
    assert sixth["message"].startswith("You have 5 open asks. Wait for an answer first")
    assert len(open_outgoing(app)) == 5  # the view disables every "Ask <name>" at 5 (FIVE_ASKS)
    assert len(ben.events("ask.received")) == received
    assert ben.answer(sent[0]["body"]["ask_id"], "no").status_code == 200
    assert len(open_outgoing(app)) == 4
    assert ask(app, accts[5]).get("ok") is True


def test_ask_message_length_and_cleaning(keycloak, apps):
    """12.46 (E4007): 200 characters accepted; 201 -> HTTP 400 and no ask; "Need it\\r\\nfor a demo\\u0007" is
    stored as "Need it for a demo"."""
    ana, ben = people(keycloak, new_group(keycloak, "dsk"), "Ana", "Ben")
    a200, a201, a_ctl = (account(ben, label=f"Claude {i}") for i in range(3))
    app = apps(ana)
    assert ask(app, a200, message="m" * 200)["body"]["message"] == "m" * 200
    r = ask(app, a201, message="m" * 201)
    assert r["error"] == "http" and r["status"] == 400, r
    assert ask(app, a_ctl, message="Need it\r\nfor a demo\u0007")["body"]["message"] == "Need it for a demo"
    assert sorted(a["account_id"] for a in open_outgoing(app)) == sorted([a200, a_ctl])


def test_two_yes_answers_at_once(keycloak, apps):
    """12.71 (X412): limit 60, gifts 20, asks from Ana 30 and Ben 30 answered "Yes" at the same moment from two
    devices: exactly one gift; the other answer gets "Not enough room left to give"; gifts stay <= 60."""
    kenji, priya, ana, ben = people(keycloak, new_group(keycloak, "dsk"), "Kenji", "Priya", "Ana", "Ben")
    acct = account(kenji, limit_pct=60)
    first = priya.ask(acct, 20).json()["ask_id"]
    assert kenji.answer(first, amount=20).status_code == 200
    asks = [p.ask(acct, 30).json()["ask_id"] for p in (ana, ben)]
    devices = [apps(kenji), apps(kenji)]
    for d, a in zip(devices, asks, strict=True):
        d.start("call", method="POST", path=f"/api/app/asks/{a}/answer", body={"answer": "yes", "amount": 30})
    answers = [d.answer() for d in devices]
    ok = [r for r in answers if r.get("ok")]
    refused = [r for r in answers if not r.get("ok")]
    assert len(ok) == 1 and ok[0]["body"]["gift"] is not None, answers
    assert refused[0]["status"] == 409 and refused[0]["message"] == "Not enough room left to give", answers
    gifts = [g for g in _state(acct)["gifts"] if g["status"] != "ended"]
    assert sorted(g["amount"] for g in gifts) == [20, 30] and sum(g["amount"] for g in gifts) <= 60


def _state(acct: str) -> dict:
    out = _py("state", account=acct)
    assert isinstance(out, dict)
    return out


def test_yes_on_a_stale_card(keycloak, apps):
    """12.72 (X413): the card was drawn with room 10; another gift then leaves room 5; "Yes, give 10%" on the stale
    card: the server re-checks, no gift is created and the answer is "Not enough room left to give"."""
    kenji, priya, ana, ben = people(keycloak, new_group(keycloak, "dsk"), "Kenji", "Priya", "Ana", "Ben")
    acct = account(kenji, limit_pct=60)
    assert kenji.answer(priya.ask(acct, 50).json()["ask_id"], amount=50).status_code == 200
    app = apps(kenji)
    card_ask = ana.ask(acct, 10).json()["ask_id"]
    card = next(a for a in call(app, "GET", "/api/app/asks")["body"]["incoming"] if a["ask_id"] == card_ask)
    assert float(card["max_give"]) == 10 and card["room_ok"] is True
    assert kenji.answer(ben.ask(acct, 5).json()["ask_id"], amount=5).status_code == 200
    r = call(app, "POST", f"/api/app/asks/{card_ask}/answer", {"answer": "yes", "amount": 10})
    assert r["error"] == "http" and r["status"] == 409 and r["message"] == "Not enough room left to give", r
    assert sorted(g["amount"] for g in _state(acct)["gifts"]) == [5, 50]


def items(q: dict) -> list[str]:
    return [i["account_id"] if i["kind"] == "own" else i["gift_id"] or "spare" for i in q["items"]]


def gift_to(asker: Person, owner: Person, acct: str) -> str:
    r = asker.ask(acct, 10)
    assert r.status_code == 201, r.text
    return owner.answer(r.json()["ask_id"], amount=10).json()["gift"]["gift_id"]


def test_new_own_account_joins_after_own_items(deepseek_at_fake, keycloak, apps):  # noqa: F811
    """12.45 (E4006): queue "Own A, Gift Ana, Own B, Gift Kenji, spare"; connecting own account C gives "Own A,
    Gift Ana, Own B, Own C, Gift Kenji, spare"."""
    tomas, ana, kenji = people(keycloak, new_group(keycloak, "dsk"), "Tomas", "Ana", "Kenji")
    app = apps(tomas)

    def own() -> str:
        body = {"provider_id": "deepseek", "api_key": f"sk-{uuid.uuid4().hex}", "weekly_budget_usd": 10}
        r = call(app, "POST", "/api/app/accounts", body)
        assert r.get("ok"), r
        return r["body"]["id"]

    a, b = own(), own()
    g_ana, g_kenji = gift_to(tomas, ana, account(ana)), gift_to(tomas, kenji, account(kenji))
    order = [a, g_ana, b, g_kenji, "spare"]
    q = call(app, "GET", "/api/app/queue")["body"]
    by_id = {x: i for i, x in zip(q["items"], items(q), strict=True)}
    assert sorted(by_id) == sorted(order)
    put = call(app, "PUT", "/api/app/queue", {"items": [by_id[x] for x in order]})
    assert items(put["body"]) == order, put
    c = own()
    assert items(call(app, "GET", "/api/app/queue")["body"]) == [a, g_ana, b, c, g_kenji, "spare"]


class World(KcWorld):
    def id(self, name: str) -> str:
        return name


def test_queue_moves(keycloak, apps, litellm_admin, fake):
    """12.59 (F414): queue "Own A, Gift Ana, Gift Kenji, spare": the same order changes nothing; the
    spare tokens move while the group lets members move them (`spareMovable`), else that order is refused and the
    order kept; item 3 up gives "Own A, Gift Kenji, Gift Ana,
    spare" and the next request is served from Kenji's gift before Ana's."""
    from test_sharing_gateway import connect, served_by

    world = World(litellm_admin["a"])
    try:
        tomas, ana, kenji = people(keycloak, new_group(keycloak, "dsk"), "Tomas", "Ana", "Kenji")
        own_a = str(uuid.uuid4())  # serves another model: the next request goes to the gifts
        account(tomas, id=own_a, deployment_id=f"dep-{own_a}", label="Own A")
        world.account(own_a, tomas.id, tomas.group, models=["something-else"])
        ana_acct, kenji_acct = (
            connect(world, ana, "Ana Claude", sharing=False),
            connect(world, kenji, "Kenji Claude", sharing=False),
        )
        g_ana, g_kenji = gift_to(tomas, ana, ana_acct), gift_to(tomas, kenji, kenji_acct)
        app = apps(tomas)
        q = call(app, "GET", "/api/app/queue")["body"]
        by_id = {x: i for i, x in zip(q["items"], items(q), strict=True)}
        start = [own_a, g_ana, g_kenji, "spare"]
        assert call(app, "PUT", "/api/app/queue", {"items": [by_id[x] for x in start]})["ok"]
        assert items(call(app, "PUT", "/api/app/queue", {"items": [by_id[x] for x in start]})["body"]) == start
        spare_third = {"items": [by_id[x] for x in [own_a, g_ana, "spare", g_kenji]]}
        assert items(call(app, "PUT", "/api/app/queue", spare_third)["body"]) == [own_a, g_ana, "spare", g_kenji]
        members.rules(tomas.group, {"spareMovable": False})
        assert items(call(app, "GET", "/api/app/queue")["body"]) == start  # last again in every queue
        bad = call(app, "PUT", "/api/app/queue", spare_third)
        assert bad["error"] == "http" and bad["status"] == 400, bad
        assert items(call(app, "GET", "/api/app/queue")["body"]) == start
        key = world.key(tomas.id)
        assert wait_until(lambda: served_by(fake, key, world.model, ana_acct), timeout=30)  # before the move
        moved = [own_a, g_kenji, g_ana, "spare"]
        assert items(call(app, "PUT", "/api/app/queue", {"items": [by_id[x] for x in moved]})["body"]) == moved
        assert wait_until(lambda: served_by(fake, key, world.model, kenji_acct), timeout=30)
    finally:
        world.close()


def test_said_no_a_day_ago(keycloak, apps, clock):
    """12.25 (E464): Kenji said "No thanks" at T; at T+23h59m the list keeps "Ask Kenji" disabled with the reason
    (the view disables the button when `can_ask` is false and shows `reason`); at T+24h00m it is enabled again."""
    ana, kenji = people(keycloak, new_group(keycloak, "dsk"), "Ana", "Kenji")
    acct = account(kenji, label="Claude Max")
    app = apps(ana)
    asked = ask(app, acct)
    assert kenji.answer(asked["body"]["ask_id"], "no").status_code == 200

    def row() -> tuple[bool, str | None]:
        (r,) = [x for x in call(app, "GET", "/api/app/group/accounts")["body"] if x["account_id"] == acct]
        return r["can_ask"], r["reason"]

    clock.advance(23 * 3600 + 59 * 60)
    assert row() == (False, "They said no less than a day ago")
    clock.advance(60)
    assert row() == (True, None)
    assert ask(app, acct).get("ok") is True
