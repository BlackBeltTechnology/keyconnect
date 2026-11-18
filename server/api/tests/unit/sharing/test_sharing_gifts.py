"""L1: gift labels (8.14) and "gift almost gone" (8.28)."""

from keyconnect_api.db.models import AppEventRow, User
from keyconnect_api.sharing import gifts, hooks, rules
from keyconnect_plugin.ledger import keys
from sqlalchemy import select


def test_labels_name_the_longest_window():
    assert rules.window_label(["5h", "7d"], "subscription_window") == "every week"
    assert rules.window_label(["1d"], "subscription_window") == "every day"
    assert rules.window_label(["1mo"], "subscription_requests") == "every month"
    assert rules.window_label(["5h"], "subscription_window") == "every 5 hours"
    assert rules.window_label([], "metered") == "every week"


def test_almost_gone_once_per_window():
    seen: dict[str, int] = {}
    hits = []
    for used, reset in ((7.9, 1), (8.0, 1), (9.5, 1), (8.0, 2)):
        hit = rules.almost_gone(10.0, {"5h": (used, reset), "7d": (5.0, 9)}, seen)
        hits.append(1 if hit else 0)
        if hit:
            seen[hit[0]] = hit[1]
    assert hits == [0, 1, 0, 1]


async def _set_use(world, a, gid, used, reset):
    aid = str(a)
    await world.redis.sadd(keys.account_windows(account_id=aid), "5h", "7d")
    await world.redis.hset(keys.window(account_id=aid, window="5h"), mapping={"reset_ms": reset})
    await world.redis.hset(keys.window(account_id=aid, window="7d"), mapping={"reset_ms": 99})
    await world.redis.hset(keys.attribution(account_id=aid, window="5h", reset_ms=str(reset)), f"gift:{gid}", used)
    await world.redis.hset(keys.attribution(account_id=aid, window="7d", reset_ms="99"), f"gift:{gid}", 5.0)


async def _check(world):
    async with world.sessions() as s:
        n = await gifts.check_almost_gone(s, world.clock.dt())
        await s.commit()
    await hooks.drain()
    return n


async def test_almost_gone_respects_setting_and_notifies_once(world):
    a = await world.account("ben")
    g = await world.gift(a, "tomas", 10)
    await _set_use(world, a, g, 8.0, 1000)
    assert await _check(world) == 0  # off by default
    async with world.sessions() as s:
        (await s.get(User, "tomas")).notification_prefs = {"gift_almost_gone": True}
        await s.commit()
    assert [await _check(world) for _ in range(2)] == [1, 0]
    await _set_use(world, a, g, 9.5, 1000)
    assert await _check(world) == 0
    await _set_use(world, a, g, 8.0, 2000)
    assert await _check(world) == 1
    async with world.sessions() as s:
        rows = list((await s.execute(select(AppEventRow).where(AppEventRow.type == "gift.almost_gone"))).scalars())
    assert [r.payload["window"] for r in rows] == ["5h", "5h"]
