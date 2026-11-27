"""L1: frozen `end_ties` (group change), `account_gone` (disconnect) and the sweeper (expiry, purge)."""

import uuid
from datetime import timedelta

from keyconnect_api.db.models import Account, ApiKey, AppEventRow, Ask, Gift
from keyconnect_api.identity import tenancy
from keyconnect_api.sharing import account_gone, hooks, queue, sweep
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.ops import Ledger
from sqlalchemy import func, select


async def _ask(api, a, user, amount=10):
    api.as_(user)
    r = await api.post("/api/app/asks", json={"account_id": str(a), "amount": amount})
    assert r.status_code == 201, r.text
    return r.json()["ask_id"]


async def test_end_ties_via_tenancy(api, world):
    ana = await world.account("ana", label="Ana's")
    ben = await world.account("ben", label="Ben's")
    g_given = await world.gift(ana, "tomas", 10)
    g_recv = await world.gift(ben, "ana", 10)
    ask_out = await _ask(api, ben, "ana")
    ask_in = await _ask(api, ana, "priya")
    async with world.sessions() as s:
        s.add(ApiKey(user_id="ana", name="k", prefix="sk-kc-x", token_hash="h-ana"))
        await queue.ensure(s, "ana")
        await queue.ensure(s, "tomas")
        await s.commit()
    await hooks.drain()
    await Ledger(world.redis).pin("h-ana", "c1", str(ben), "m", 0, 3_600_000)
    async with world.sessions() as s:
        await tenancy.end_ties(s, "ana", "group_change")  # the identity caller, through its frozen lookup
        await s.commit()
    await hooks.drain()
    async with world.sessions() as s:
        assert {(await s.get(Gift, g)).status for g in (g_given, g_recv)} == {"ended"}
        statuses = {(await s.get(Ask, uuid.UUID(x))).status for x in (ask_out, ask_in)}
        assert statuses == {"closed"}
    assert await world.redis.lrange(keys.queue(user_id="ana"), 0, -1) == [f"own:{ana}", "spare"]
    assert await world.redis.lrange(keys.queue(user_id="tomas"), 0, -1) == ["spare"]
    assert await world.redis.exists(keys.pin(key_hash="h-ana", conv_hash="c1")) == 0
    api.as_("ben")
    assert (await api.post(f"/api/app/asks/{ask_out}/answer", json={"answer": "yes"})).status_code == 409


async def test_account_gone_ends_gifts_and_closes_asks(api, world):
    k = await world.account("kenji", label="Gemini Pro")
    g = await world.gift(k, "tomas", 10)
    ask = await _ask(api, k, "ben")
    async with world.sessions() as s:
        acc = await s.get(Account, k, with_for_update=True)
        acc.status = "disconnected"
        await account_gone(s, k)
        await s.commit()
    await hooks.drain()
    async with world.sessions() as s:
        assert (await s.get(Gift, g)).end_reason == "account_removed"
        assert (await s.get(Ask, uuid.UUID(ask))).close_reason == "account_disconnected"
    api.as_("kenji")
    assert (await api.post(f"/api/app/asks/{ask}/answer", json={"answer": "yes"})).status_code == 409
    assert await world.redis.exists(keys.gift(gift_id=str(g))) == 0


async def test_sweeper_expires_asks_ends_gifts_and_purges(api, world, clock):
    a = await world.account("ben")
    ask = await _ask(api, a, "priya")
    api.as_("priya")
    k = await world.account("kenji", windows=("7d",))
    one_day = await _ask(api, k, "tomas")
    api.as_("kenji")
    r = await api.post(f"/api/app/asks/{one_day}/answer", json={"answer": "yes"})
    assert r.status_code == 200
    async with world.sessions() as s:
        s.add(AppEventRow(user_id="ben", type="resync", payload={}, created_at=clock.dt() - timedelta(days=15)))
        await s.commit()
    clock.advance(7 * 86400 + 1)
    out = await sweep.tick()
    await hooks.drain()
    assert out == {"asks_expired": 1, "gifts_ended": 1, "events_purged": 1, "almost_gone": 0, "running_low": 0}
    async with world.sessions() as s:
        assert (await s.get(Ask, uuid.UUID(ask))).status == "expired"
        assert (await s.execute(select(func.count()).select_from(Gift).where(Gift.status == "ended"))).scalar_one() == 1
    assert await world.redis.lrange(keys.queue(user_id="tomas"), 0, -1) == ["spare"]
    assert (await sweep.tick())["asks_expired"] == 0


async def test_remirror_all_rebuilds(api, world):
    a = await world.account("ben")
    g = await world.gift(a, "tomas", 10)
    async with world.sessions() as s:
        await queue.ensure(s, "tomas")
        await s.commit()
    await hooks.drain()
    await world.redis.flushall()
    assert await sweep.remirror_all() > 0
    assert await world.redis.lrange(keys.queue(user_id="tomas"), 0, -1) == [f"gift:{g}", "spare"]
    assert await world.redis.smembers(keys.account_gifts(account_id=str(a))) == {str(g)}
    assert await world.redis.hget(keys.account(account_id=str(a)), "sharing") == "1"
