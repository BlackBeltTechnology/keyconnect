"""L1: asks and gifts across ask-only groups (share-requests "Asks and gifts across ask-only groups", "Group change
ends sharing ties" ask-only link; identity "Home group and ask-only groups"). Ana's home is "platform"; she is also
a member of "data" (ask-only). Olga's home is "data"."""

from keyconnect_api.db.models import Ask, Gift, Membership
from keyconnect_api.identity import tenancy
from keyconnect_api.sharing import hooks
from sqlalchemy import select


async def _link(world, user="ana", group="g-data"):
    async with world.sessions() as s, s.begin():
        s.add(Membership(user_id=user, group_id=group))
        s.add(Membership(user_id=user, group_id={"olga": "g-data"}.get(user, "g-platform")))


async def _ask(api, account_id, amount, user, group):
    api.as_(user, group)
    return await api.post("/api/app/asks", json={"account_id": str(account_id), "amount": amount})


async def test_ask_across_groups_uses_the_owners_rules(api, world):
    await _link(world)
    await world.rules("g-data", biggestGift=20)
    gpt = await world.account("olga", "GPT Team")
    assert (await _ask(api, gpt, 25, "ana", "g-platform")).status_code == 400  # data's biggest gift is 20%
    r = await _ask(api, gpt, 20, "ana", "g-platform")
    assert r.status_code == 201, r.text
    api.as_("olga", "g-data")
    ans = await api.post(f"/api/app/asks/{r.json()['ask_id']}/answer", json={"answer": "yes"})
    assert ans.status_code == 200, ans.text
    api.as_("ana", "g-platform")
    q = (await api.get("/api/app/queue")).json()
    assert [i["kind"] for i in q["items"]] == ["gift", "spare"]
    assert q["spare"] == []  # data's accounts are never in Ana's spare tokens


async def test_asked_from_the_other_side(api, world):
    await _link(world)
    mine = await world.account("ana", "Claude Ana")
    assert (await _ask(api, mine, 10, "olga", "g-data")).status_code == 201


async def test_not_linked_is_refused(api, world):
    gpt = await world.account("olga", "GPT Team")
    assert (await _ask(api, gpt, 10, "tomas", "g-platform")).status_code == 404


async def test_askable_lists_linked_accounts_after_the_home_group(api, world):
    await _link(world)
    await world.account("ben", "Claude1")
    await world.account("olga", "GPT Team")
    api.as_("ana", "g-platform")
    rows = (await api.get("/api/app/group/accounts")).json()
    assert [(r["label"], r["group_name"], r["ask_only"]) for r in rows] == [
        ("Claude1", None, False),
        ("GPT Team", "data", True),
    ]
    api.as_("tomas", "g-platform")
    assert [r["label"] for r in (await api.get("/api/app/group/accounts")).json()] == ["Claude1"]


async def test_losing_the_ask_only_group_ends_only_those_ties(api, world):
    await _link(world)
    gpt = await world.account("olga", "GPT Team")
    claude = await world.account("ben", "Claude1")
    from_olga = await world.gift(gpt, "ana", 10)
    from_ben = await world.gift(claude, "ana", 10)
    mine = await world.account("ana", "Claude Ana")
    r = await _ask(api, mine, 10, "olga", "g-data")
    assert r.status_code == 201
    async with world.sessions() as s:
        gone = Membership.__table__.delete().where(Membership.user_id == "ana", Membership.group_id == "g-data")
        await s.execute(gone)
        await tenancy.end_ties_with(s, "ana", "g-data")
        await s.commit()
    await hooks.drain()
    async with world.sessions() as s:
        status = {g.id: g.status for g in (await s.execute(select(Gift))).scalars()}
        ask = (await s.execute(select(Ask))).scalar_one()
    assert status[from_olga] == "ended" and status[from_ben] == "active"
    assert ask.status == "closed"
