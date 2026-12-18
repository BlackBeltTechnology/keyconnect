"""L1: asks and answers through `/api/app/asks*` (share-requests "Ask someone for tokens" .. "Notification
answers check the room"), tasks 8.5-8.8, 8.10-8.12, 8.26, 8.27, 8.47 and the acceptance rules."""

import asyncio
from decimal import Decimal

from keyconnect_api.db.models import AppEventRow, Ask, AuditEvent, Gift
from keyconnect_api.sharing import asks, rules
from sqlalchemy import func, select

D = Decimal
DAY = 86400


async def _ask(api, account_id, amount, user="priya", **kw):
    api.as_(user)
    return await api.post("/api/app/asks", json={"account_id": str(account_id), "amount": amount, **kw})


async def _answer(api, ask_id, answer="yes", amount=None, user="ben"):
    api.as_(user)
    body = {"answer": answer} | ({"amount": amount} if amount is not None else {})
    return await api.post(f"/api/app/asks/{ask_id}/answer", json=body)


async def _events(deps, user, type_=None):
    async with deps.sessions() as s:
        q = select(AppEventRow).where(AppEventRow.user_id == user).order_by(AppEventRow.id)
        rows = list((await s.execute(q)).scalars())
    return [r for r in rows if type_ is None or r.type == type_]


# ------------------------------------------------------------------ 8.5 amounts, durations, sheet ranges
async def test_ask_amounts_steps_and_biggest_gift(api, world):
    accts = [await world.account(o, label=f"A-{o}") for o in ("ben", "kenji", "tomas", "ana", "cara", "dan")]
    assert (await _ask(api, accts[0], 0)).status_code == 422
    assert (await _ask(api, accts[0], 5)).status_code == 201
    assert (await _ask(api, accts[1], 12)).status_code == 400
    assert (await _ask(api, accts[1], 50)).status_code == 201
    assert (await _ask(api, accts[2], 55)).status_code == 400
    assert (await _ask(api, accts[2], 20, duration="2 weeks")).status_code == 422
    assert (await _ask(api, accts[2], 20, duration="until_stopped")).status_code == 201


def test_ask_sheet_ranges():
    r15 = {"biggestGift": 15}
    assert rules.biggest(r15, "subscription_window", None) == 15
    assert rules.ask_default(r15, "subscription_window", None) == 15
    r50 = {"biggestGift": 50}
    assert rules.step("metered", 30) == D("1.50")
    assert rules.biggest(r50, "metered", 30) == D("15.00")
    assert rules.ask_default(r50, "metered", 30) == D("6.00")
    assert rules.ask_default(r50, "metered", 100) == D("20.00")  # spec: $5..$50, starting at $20
    for ok in ("1.50", "15.00", "4.50"):
        rules.check_ask_amount(D(ok), r50, "metered", 30)
    for bad in ("1.00", "16.50", "2.00"):
        try:
            rules.check_ask_amount(D(bad), r50, "metered", 30)
        except rules.Invalid:
            continue
        raise AssertionError(bad)


async def test_dollar_ask_above_biggest_rejected(api, world):
    a = await world.account("ben", plan="metered", budget=100, limit_pct=60, windows=())
    assert (await _ask(api, a, 55)).status_code == 400
    assert (await _ask(api, a, 50)).status_code == 201


# ------------------------------------------------------------------ 8.6 room to ask
def test_room_to_ask_threshold():
    assert rules.room_ok(D("4.9"), "subscription_window", None) is False
    assert rules.room_ok(D("5.0"), "subscription_window", None) is True


async def test_not_enough_room_to_ask(api, world):
    a = await world.account("ben", limit_pct=50)
    await world.gift(a, "tomas", 25)
    await world.gift(a, "kenji", 25)
    r = await _ask(api, a, 10)
    assert r.status_code == 409 and r.json()["error"]["message"] == "Not enough room to ask"
    assert await _events(api_deps(api), "ben") == []


def api_deps(api):
    from keyconnect_api.sharing import service

    return service.get()


# ------------------------------------------------------------------ acceptance rules
async def test_self_ask_unlimited_other_group_unknown_rejected(api, world):
    import uuid

    own = await world.account("priya")
    unl = await world.account("ben", plan="unlimited", limit_pct=None, windows=())
    other = await world.account("olga")
    assert (await _ask(api, own, 10)).status_code == 400
    assert (await _ask(api, unl, 10)).status_code == 400
    assert (await _ask(api, other, 10)).status_code == 404
    assert (await _ask(api, uuid.uuid4(), 10)).status_code == 404
    for u in ("ben", "olga"):
        assert await _events(api_deps(api), u) == []


async def test_account_state_blocks_ask(api, world):
    cases = {
        "needs_login": ({"status": "needs_login"}, "Needs sign-in"),
        "admin": ({"status": "paused", "paused_by": "admin"}, "Paused by an admin"),
        "failing": ({"status": "refresh_failing"}, "Not available right now"),
    }
    for _, (kw, msg) in cases.items():
        a = await world.account("kenji", **kw)
        r = await _ask(api, a, 10)
        assert r.status_code == 409 and r.json()["error"]["message"] == msg
    assert await _events(api_deps(api), "kenji") == []


async def test_duplicate_open_ask_rejected(api, world):
    a = await world.account("ben")
    assert (await _ask(api, a, 10)).status_code == 201
    assert (await _ask(api, a, 15)).status_code == 409


async def test_parallel_duplicate_ask_one_open_one_notification(api, world):
    a = await world.account("kenji")
    rs = await asyncio.gather(*[_ask(api, a, 10) for _ in range(2)])
    assert sorted(r.status_code for r in rs) == [201, 409]
    async with world.sessions() as s:
        assert (await s.execute(select(func.count()).select_from(Ask))).scalar_one() == 1
    assert len(await _events(world.deps, "kenji", "ask.received")) == 1


# ------------------------------------------------------------------ 8.7 asking again after no
async def test_repeat_after_no_waits_24_hours(api, world, clock):
    a = await world.account("ben")
    ask = (await _ask(api, a, 10)).json()
    assert (await _answer(api, ask["ask_id"], "no")).status_code == 200
    clock.advance(DAY - 60)
    r = await _ask(api, a, 10)
    assert r.status_code == 409 and r.json()["error"]["message"] == asks.SAID_NO
    # The askable list says why before the user tries (desktop-client E464).
    (row,) = (await api.get("/api/app/group/accounts")).json()
    assert (row["can_ask"], row["reason"]) == (False, "They said no less than a day ago")
    clock.advance(120)
    (row,) = (await api.get("/api/app/group/accounts")).json()
    assert (row["can_ask"], row["reason"]) == (True, None)
    assert (await _ask(api, a, 10)).status_code == 201


# ------------------------------------------------------------------ 8.8 closed asks do not count
async def test_sixth_ask_after_expiry_or_answer(api, world, clock):
    owners = ["ben", "kenji", "tomas", "ana", "cara"]
    accts = [await world.account(o, label=f"A-{o}") for o in owners]
    extra = [await world.account("dan", label=f"D{i}") for i in range(3)]
    ids = []
    for i, a in enumerate(accts):
        ids.append((await _ask(api, a, 10)).json()["ask_id"])
        if i == 0:
            clock.advance(3600)  # the first ask is older
    assert (await _ask(api, extra[0], 10)).status_code == 409  # sixth open ask
    clock.advance(7 * DAY - 1800)  # first ask expired, the others not yet
    assert (await _ask(api, extra[0], 10)).status_code == 201
    assert (await _answer(api, ids[1], "yes", user="kenji")).status_code == 200
    assert (await _ask(api, extra[1], 10)).status_code == 201
    assert (await _ask(api, extra[2], 10)).status_code == 409


# ------------------------------------------------------------------ 8.10 expiry
async def test_answer_before_and_after_expiry(api, world, clock):
    a = await world.account("ben")
    k = await world.account("kenji")
    first = (await _ask(api, a, 10)).json()["ask_id"]
    second = (await _ask(api, k, 10)).json()["ask_id"]
    clock.advance(7 * DAY - 60)
    assert (await _answer(api, first, "no")).status_code == 200
    clock.advance(120)
    r = await _answer(api, second, "no", user="kenji")
    assert r.status_code == 409
    async with world.sessions() as s:
        assert (await s.get(Ask, __import__("uuid").UUID(second))).status == "expired"


async def test_group_ask_expiry_three_days(api, world, clock):
    await world.rules(askExpiryDays=3)
    a = await world.account("ben")
    ask = (await _ask(api, a, 10)).json()["ask_id"]
    clock.advance(3 * DAY + 60)
    api.as_("ben")
    assert (await api.get("/api/app/asks")).json()["incoming"] == []
    assert (await _answer(api, ask, "yes")).status_code == 409
    api.as_("priya")
    out = (await api.get("/api/app/asks")).json()["outgoing"]
    assert [x["status"] for x in out] == ["expired"]


# ------------------------------------------------------------------ 8.11 / 8.12 answer caps
async def test_answer_capped_by_room_percent(api, world):
    a = await world.account("ben", limit_pct=60)
    await world.gift(a, "tomas", 15)
    ask = (await _ask(api, a, 50)).json()["ask_id"]
    api.as_("ben")
    card = (await api.get("/api/app/asks")).json()["incoming"][0]
    assert D(card["max_give"]) == 45 and card["room_ok"] is True
    r = await _answer(api, ask, "yes", 50)
    assert r.status_code == 409 and r.json()["error"]["type"] == "keyconnect_conflict"
    r = await _answer(api, ask, "yes", 45)
    assert r.status_code == 200 and D(r.json()["gift"]["amount"]) == 45


async def test_answer_capped_by_room_dollars(api, world):
    await world.rules(biggestGift=50)
    a = await world.account("ben", plan="metered", budget=100, limit_pct=40, windows=())
    await world.gift(a, "tomas", "25.00", unit="usd")
    ask = (await _ask(api, a, 20)).json()["ask_id"]
    api.as_("ben")
    card = (await api.get("/api/app/asks")).json()["incoming"][0]
    assert D(card["max_give"]) == 15
    assert (await _answer(api, ask, "yes", 20)).status_code == 409
    r = await _answer(api, ask, "yes", 15)
    assert (
        r.status_code == 200 and r.json()["gift"]["unit"] == "usd" and r.json()["gift"]["window_label"] == "every week"
    )


def test_room_not_a_step_multiple():
    assert rules.max_give(D("47.50"), "metered", 100) == 45


# ------------------------------------------------------------------ 8.26 / 8.27 notification payloads
async def test_notification_payloads(api, world):
    a = await world.account("ben", limit_pct=40)
    await world.gift(a, "tomas", 20)
    await _ask(api, a, 30)
    (ev,) = await _events(world.deps, "ben", "ask.received")
    assert [x["label"] for x in ev.payload["actions"]] == ["Yes, give 20%", "Open", "Later"]
    assert ev.payload["asker"] == {"user_id": "priya", "name": "Priya"} and ev.payload["room_ok"] is True
    # Kenji gives Ben 25% of "Gemini Pro" (daily window) landing at position 5
    for i in range(3):
        await world.account("ben", label=f"Own-{i}")
    g = await world.account("kenji", label="Gemini Pro", windows=("1d",), provider="gemini")
    ask = (await _ask(api, g, 25, user="ben")).json()["ask_id"]
    assert (await _answer(api, ask, "yes", user="kenji")).status_code == 200
    (yes,) = await _events(world.deps, "ben", "ask.answered")
    assert yes.payload["title"] == "Kenji said yes"
    assert yes.payload["text"] == "You get 25% of Gemini Pro every day. It's number 5 in your queue."
    assert yes.payload["queue_position"] == 5


def test_notification_room_threshold():
    labels = [x["label"] for x in rules.ask_actions(D(10), D("4.9"), "subscription_window", None)]
    assert labels == ["Open", "Later"]
    labels = [x["label"] for x in rules.ask_actions(D(10), D("5.0"), "subscription_window", None)]
    assert labels == ["Yes, give 5%", "Open", "Later"]


async def test_full_limit_card_shows_no_room(api, world):
    a = await world.account("ben", limit_pct=50)
    await world.gift(a, "tomas", 25)
    await world.gift(a, "kenji", 20)
    await _ask(api, a, 10)
    (ev,) = await _events(world.deps, "ben", "ask.received")
    assert ev.payload["room_ok"] is True and ev.payload["actions"][0]["label"] == "Yes, give 5%"
    await world.gift(a, "cara", 5)
    api.as_("ben")
    card = (await api.get("/api/app/asks")).json()["incoming"][0]
    assert card["room_ok"] is False and D(card["max_give"]) == 0


# ------------------------------------------------------------------ 8.47 message cleaning
async def test_ask_message_cleaned_and_capped(api, world):
    accts = [await world.account(o) for o in ("ben", "kenji", "tomas", "ana")]
    r = await _ask(api, accts[0], 10, message="a\nb")
    assert r.status_code == 201 and r.json()["message"] == "a b"
    assert (await _ask(api, accts[1], 10, message="x\u0007y")).json()["message"] == "xy"
    assert (await _ask(api, accts[2], 10, message="m" * 200)).status_code == 201
    r = await _ask(api, accts[3], 10, message="m" * 201)
    assert r.status_code == 400


# ------------------------------------------------------------------ yes, no, audit
async def test_yes_creates_gift_joins_queue_and_is_audited(api, world):
    a = await world.account("ben", label="Claude Max 20x")
    ask = (await _ask(api, a, 20)).json()["ask_id"]
    r = await _answer(api, ask, "yes")
    body = r.json()
    assert body["ask"]["status"] == "yes" and body["gift"]["window_label"] == "every week"
    api.as_("ben")
    assert (await api.get("/api/app/asks")).json()["incoming"] == []
    api.as_("priya")
    q = (await api.get("/api/app/queue")).json()["items"]
    assert [i["kind"] for i in q] == ["gift", "spare"] and q[0]["new"] is True
    async with world.sessions() as s:
        actions = sorted((await s.execute(select(AuditEvent.action))).scalars())
    assert actions == ["ask.answer", "gift.create"]


async def test_no_thanks_has_no_reason_and_is_audited(api, world):
    a = await world.account("ben")
    ask = await _answer_flow(api, a, "no")
    assert ask.status_code == 200 and ask.json()["gift"] is None
    (ev,) = await _events(world.deps, "priya", "ask.answered")
    assert ev.payload == {"ask_id": ask.json()["ask"]["ask_id"], "answer": "no"}
    async with world.sessions() as s:
        row = (await s.execute(select(AuditEvent))).scalar_one()
    assert (row.actor, row.action, row.before, row.after, row.source) == (
        "ben",
        "ask.answer",
        {"status": "open"},
        {"status": "no"},
        "app",
    )
    async with world.sessions() as s:
        assert (await s.execute(select(func.count()).select_from(Gift))).scalar_one() == 0


async def _answer_flow(api, a, answer):
    ask = (await _ask(api, a, 10)).json()["ask_id"]
    return await _answer(api, ask, answer)


async def test_concurrent_approvals_never_exceed_room(api, world):
    a = await world.account("ben", limit_pct=45)
    people = ["priya", "kenji", "tomas", "ana", "cara", "dan"]
    ids = [(await _ask(api, a, 10, user=p)).json()["ask_id"] for p in people]
    rs = await asyncio.gather(*[_answer(api, i, "yes") for i in ids])
    assert sorted(r.status_code for r in rs) == [200] * 4 + [409] * 2
    async with world.sessions() as s:
        total = (await s.execute(select(func.sum(Gift.amount)).where(Gift.status == "active"))).scalar_one()
    assert total == 40
    async with world.sessions() as s:
        acct = await s.get(__import__("keyconnect_api.db.models", fromlist=["Account"]).Account, a)
        assert await asks.store.room(s, acct) == 5


# ------------------------------------------------------------------ account names in asks and gifts
async def test_named_account_in_asks_gifts_and_lists(api, world):
    """share-requests "Account names in asks and gifts": a chosen name travels with its provider."""
    a = await world.account("ben", label="Work")
    await _ask(api, a, 20)
    (ev,) = await _events(world.deps, "ben", "ask.received")
    assert ev.payload["text"] == "Priya asks: can I get 20% of your 'Work' (Claude) every week?"
    api.as_("priya")
    (row,) = [x for x in (await api.get("/api/app/group/accounts")).json() if x["account_id"] == str(a)]
    assert (row["label"], row["provider_name"]) == ("Work", "Claude")
    out = (await api.get("/api/app/asks")).json()["outgoing"][0]
    assert (out["account_label"], out["provider_name"]) == ("Work", "Claude")
    ask = out["ask_id"]
    assert (await _answer(api, ask, "yes")).status_code == 200
    (yes,) = await _events(world.deps, "priya", "ask.answered")
    assert yes.payload["text"].startswith("You get 20% of 'Work' (Claude) every week.")
    api.as_("priya")
    (g,) = (await api.get("/api/app/gifts")).json()["received"]
    assert (g["account_label"], g["provider_name"]) == ("Work", "Claude")
    n = await world.account("ben", label="Claude 2")
    await _ask(api, n, 10)
    ev2 = (await _events(world.deps, "ben", "ask.received"))[-1]
    assert ev2.payload["text"] == "Priya asks: can I get 10% of your Claude 2 every week?"


async def test_askable_last_asked_first_then_room(api, world, clock):
    """desktop-client "Last asked first" (9.5): newest ask first, then never-asked accounts by most room left;
    each row carries the caller's `last_asked_at`."""
    anthropic = await world.account("kenji", label="Anthropic")
    ceges = await world.account("tomas", label="Rob Claude Ceges")
    await world.account("ana", label="Rob Claude Private", limit_pct=80)
    await world.account("cara", label="Small", limit_pct=30)
    api.as_("priya")
    assert (await api.post("/api/app/asks", json={"account_id": str(anthropic), "amount": 20})).status_code == 201
    clock.advance(23 * 3600)
    assert (await api.post("/api/app/asks", json={"account_id": str(ceges), "amount": 20})).status_code == 201
    clock.advance(3600)
    rows = (await api.get("/api/app/group/accounts")).json()
    assert [r["label"] for r in rows] == ["Rob Claude Ceges", "Anthropic", "Rob Claude Private", "Small"]
    assert rows[0]["last_asked_at"] > rows[1]["last_asked_at"]
    assert rows[2]["last_asked_at"] is None and rows[3]["last_asked_at"] is None
    api.as_("ben")  # another caller never asked anyone
    assert all(r["last_asked_at"] is None for r in (await api.get("/api/app/group/accounts")).json())
