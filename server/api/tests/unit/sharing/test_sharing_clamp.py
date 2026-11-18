"""L1: lowered bounds clamp stored values (quota; litellm-admin), tasks 5.14, 5.86, 7.38, 7.39, 7.51."""

from decimal import Decimal

from keyconnect_api.db.models import Account, AppEventRow, AuditEvent, Gift
from keyconnect_api.sharing import apply_bounds, hooks
from keyconnect_plugin.ledger import keys
from sqlalchemy import select


async def _setup(world, limit, gifts):
    a = await world.account("ana", limit_pct=limit)
    ids = {}
    for i, (who, pct) in enumerate(gifts):
        ids[who] = await world.gift(a, who, pct, approved_s=i)
    return a, ids


async def _clamp(world, **rules):
    await world.rules(**rules)
    async with world.sessions() as s:
        n = await apply_bounds(s, "g-platform")
        await s.commit()
    await hooks.drain()
    return n


async def _state(world, a, ids):
    async with world.sessions() as s:
        acc = await s.get(Account, a)
        gs = {w: await s.get(Gift, g) for w, g in ids.items()}
        audits = list((await s.execute(select(AuditEvent))).scalars())
        events = list((await s.execute(select(AppEventRow))).scalars())
    amounts = {w: (Decimal(0) if g.status == "ended" else g.amount) for w, g in gs.items()}
    return acc.limit_pct, amounts, audits, events


async def test_lowered_highest_ends_newest_and_shrinks_next(world):
    a, ids = await _setup(world, 75, [("ben", 30), ("cara", 20), ("dan", 15)])
    await _clamp(world, highestLimit=40, defaultLimit=40, biggestGift=40)
    limit, amounts, audits, events = await _state(world, a, ids)
    assert limit == 40 and amounts == {"ben": 30, "cara": 10, "dan": 0}
    notified = {e.user_id for e in events}
    assert notified == {"ana", "cara", "dan"}
    assert any(e.user_id == "dan" and e.type == "gift.ended" for e in events)
    # one audit row per clamp: the limit, Cara's change, Dan's end (decision: per object, as quota E267)
    assert sorted(x.action for x in audits) == ["gift.change", "gift.end", "sharing.clamp"]
    await hooks.drain()
    assert await world.redis.hget(keys.account(account_id=str(a)), "limit_pct") == "40"
    assert await world.redis.exists(keys.gift(gift_id=str(ids["dan"]))) == 0


async def test_lowered_highest_shrinks_newest_to_five(world):
    a, ids = await _setup(world, 75, [("ben", 30), ("cara", 20), ("dan", 15)])
    await _clamp(world, highestLimit=55, defaultLimit=50, biggestGift=50)
    limit, amounts, audits, events = await _state(world, a, ids)
    assert limit == 55 and amounts == {"ben": 30, "cara": 20, "dan": 5}
    assert sorted(x.action for x in audits) == ["gift.change", "sharing.clamp"]  # X144: the limit and Dan's gift
    assert {e.user_id for e in events} >= {"ana", "dan"}


async def test_two_steps_forty_then_thirty(world):
    a, ids = await _setup(world, 70, [("ben", 20), ("cara", 15), ("dan", 10)])
    await _clamp(world, highestLimit=40, defaultLimit=40, biggestGift=40)
    limit, amounts, audits, _ = await _state(world, a, ids)
    assert limit == 40 and amounts == {"ben": 20, "cara": 15, "dan": 5}
    assert len(audits) == 2
    await _clamp(world, highestLimit=30, defaultLimit=30, biggestGift=30)
    limit, amounts, audits, _ = await _state(world, a, ids)
    assert limit == 30 and amounts == {"ben": 20, "cara": 10, "dan": 0}
    assert len(audits) == 5


async def test_biggest_gift_and_highest_in_one_sync(world):
    a, ids = await _setup(world, 70, [("tomas", 30), ("priya", 25)])
    await _clamp(world, highestLimit=40, defaultLimit=40, biggestGift=20)
    limit, amounts, audits, _ = await _state(world, a, ids)
    assert limit == 40 and amounts == {"tomas": 20, "priya": 20}
    assert sorted(x.action for x in audits) == ["gift.change", "gift.change", "sharing.clamp"]
    assert await _clamp(world, highestLimit=40, defaultLimit=40, biggestGift=20) == 0  # no further shrink


async def test_thirty_five_then_thirty(world):
    a, ids = await _setup(world, 60, [("tomas", 30), ("priya", 10)])
    await _clamp(world, highestLimit=35, defaultLimit=35, biggestGift=35)
    _, amounts, _, _ = await _state(world, a, ids)
    assert amounts == {"tomas": 30, "priya": 5}
    await _clamp(world, highestLimit=30, defaultLimit=30, biggestGift=30)
    _, amounts, _, events = await _state(world, a, ids)
    assert amounts == {"tomas": 30, "priya": 0}
    ended = [e for e in events if e.user_id == "priya" and e.type == "gift.ended"]
    assert len(ended) == 1 and "ended" in ended[0].payload["text"]
