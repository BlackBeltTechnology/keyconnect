"""Request-stream consumer (tasks 3.5 consumer half, 9.5, 9.6, 9.46, 9.47 at L1 against real Redis + Postgres)."""

import uuid

import pytest
import sqlalchemy as sa
from keyconnect_api.db.models import ApiKey, OperatorAlert, RequestEventRow, User
from keyconnect_api.kpi import consumer as cmod
from keyconnect_api.kpi.consumer import DROPPED_KEY, Consumer
from keyconnect_plugin.events import CONSUMER_GROUP, REQUEST_STREAM, Dialect, RequestEvent, Source, StatusClass
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

T0_MS = 1_800_000_000_000


def event(i: int, **kw) -> dict[str, str]:
    base = dict(
        request_id=f"req-{i}",
        ts_ms=T0_MS + i,
        user_id="ana",
        group_id="g-platform",
        model="anthropic/claude-sonnet-4-5",
        dialect=Dialect.MESSAGES,
        status_class=StatusClass.SUCCESS,
    )
    base.update(kw)
    return RequestEvent(**base).to_fields()  # type: ignore[arg-type]


async def rows(sessions) -> list[RequestEventRow]:
    async with sessions() as s:
        return list((await s.scalars(sa.select(RequestEventRow).order_by(RequestEventRow.ts))).all())


async def drain(c: Consumer) -> None:
    while await c.step(block_ms=None):
        pass


async def test_sources_and_gift_giver_recorded(redis, sessions):
    c = Consumer(redis, sessions, "api-1")
    await c.setup()
    acct, gift = str(uuid.uuid4()), str(uuid.uuid4())
    await redis.xadd(REQUEST_STREAM, event(1, source=Source.OWN, account_id=acct, input_tokens=10))
    await redis.xadd(REQUEST_STREAM, event(2, source=Source.GIFT, account_id=acct, gift_id=gift, gift_giver_id="ben"))
    await redis.xadd(REQUEST_STREAM, event(3, source=Source.SPARE, account_id=acct, cost_estimate=True))
    await drain(c)
    got = await rows(sessions)
    assert [r.source for r in got] == ["own", "gift", "spare"]
    assert [r.gift_giver_id for r in got] == [None, "ben", None]
    assert {r.group_id for r in got} == {"g-platform"}
    assert got[0].input_tokens == 10 and got[2].cost_estimate is True
    assert str(got[1].gift_id) == gift
    assert (await redis.xpending(REQUEST_STREAM, CONSUMER_GROUP))["pending"] == 0


async def test_last_used_of_a_key_at_most_one_write_a_minute(redis, sessions):
    async with sessions() as s, s.begin():
        if await s.get(User, "key-owner") is None:
            s.add(User(id="key-owner", username="key-owner", display_name="Kim"))
            await s.flush()
        s.add(ApiKey(user_id="key-owner", name="laptop", prefix="sk-kc-a", token_hash="h-laptop"))
        s.add(ApiKey(user_id="key-owner", name="other", prefix="sk-kc-b", token_hash="h-other"))

    async def used(name: str) -> int | None:
        async with sessions() as s:
            at = await s.scalar(sa.select(ApiKey.last_used_at).where(ApiKey.name == name))
        return at and round(at.timestamp() * 1000) - T0_MS

    c = Consumer(redis, sessions, "api-1")
    await c.setup()
    seen = []
    for i in (2_000, 1_000, 30_000, 63_000):  # late, within the minute, after it
        await redis.xadd(REQUEST_STREAM, event(i, key_hash="h-laptop"))
        await drain(c)
        seen.append(await used("laptop"))
    assert seen == [2_000, 2_000, 2_000, 63_000]
    assert await used("other") is None


async def test_crash_before_ack_leaves_no_duplicates(redis, sessions, monkeypatch):
    c = Consumer(redis, sessions, "api-1")
    await c.setup()
    for i in range(3000):
        await redis.xadd(REQUEST_STREAM, event(i))

    async def no_ack(*a, **k):
        raise ConnectionError("killed before ack")

    monkeypatch.setattr(redis, "xack", no_ack)
    with pytest.raises(ConnectionError):
        await c.step(block_ms=None)  # 500 inserted and committed, never acked
    monkeypatch.undo()
    await drain(Consumer(redis, sessions, "api-1"))  # restart: own pending list first
    async with sessions() as s:
        assert await s.scalar(sa.select(sa.func.count()).select_from(RequestEventRow)) == 3000
    assert (await redis.xpending(REQUEST_STREAM, CONSUMER_GROUP))["pending"] == 0


async def test_dead_replica_entries_are_claimed(redis, sessions, monkeypatch):
    a = Consumer(redis, sessions, "api-a")
    await a.setup()
    await redis.xadd(REQUEST_STREAM, event(1))
    await a._read(">")  # delivered to api-a, which then dies
    monkeypatch.setattr(cmod, "CLAIM_IDLE_MS", 0)
    await drain(Consumer(redis, sessions, "api-b"))
    assert [r.request_id for r in await rows(sessions)] == ["req-1"]


async def test_postgres_down_keeps_events_in_stream(redis, sessions):
    dead = async_sessionmaker(create_async_engine("postgresql+asyncpg://127.0.0.1:1/none"))
    c = Consumer(redis, dead, "api-1")
    await c.setup()
    for i in range(600):
        await redis.xadd(REQUEST_STREAM, event(i))
    with pytest.raises(OSError):
        await c.step(block_ms=None)
    await drain(Consumer(redis, sessions, "api-1"))
    assert len(await rows(sessions)) == 600
    assert await redis.get(DROPPED_KEY) is None


async def test_overflow_counted_once_with_one_alert(redis, sessions):
    c = Consumer(redis, sessions, "api-1")
    await c.setup()
    for i in range(1, 6):
        await redis.xadd(REQUEST_STREAM, event(i), id=f"{T0_MS + i}-0")
    await redis.xtrim(
        REQUEST_STREAM, minid=f"{T0_MS + 4}-0", approximate=False
    )  # producer trim: events 1-3 aged out unread
    assert await c.check_dropped() == 3
    assert await Consumer(redis, sessions, "api-2").check_dropped() == 0  # another replica: not again
    await drain(c)
    assert [r.request_id for r in await rows(sessions)] == ["req-4", "req-5"]
    assert await redis.get(DROPPED_KEY) == "3"
    async with sessions() as s:
        alerts = (await s.scalars(sa.select(OperatorAlert))).all()
    assert [(a.incident, a.detail["dropped"]) for a in alerts] == [("request_events_dropped", 3)]
    # read events trimmed later are not dropped
    await redis.xtrim(REQUEST_STREAM, minid=f"{T0_MS + 9}-0", approximate=False)
    assert await c.check_dropped() == 0


async def test_overflow_with_whole_stream_trimmed(redis, sessions):
    c = Consumer(redis, sessions, "api-1")
    await c.setup()
    for i in range(1, 4):
        await redis.xadd(REQUEST_STREAM, event(i), id=f"{T0_MS + i}-0")
    await redis.xtrim(REQUEST_STREAM, minid=f"{T0_MS + 9}-0", approximate=False)
    assert await c.check_dropped() == 3
    await redis.xadd(REQUEST_STREAM, event(10), id=f"{T0_MS + 10}-0")
    await drain(c)
    assert [r.request_id for r in await rows(sessions)] == ["req-10"]


async def test_newer_version_and_garbage_are_acked_and_skipped(redis, sessions):
    c = Consumer(redis, sessions, "api-1")
    await c.setup()
    await redis.xadd(REQUEST_STREAM, {**event(1), "v": "99"})
    await redis.xadd(REQUEST_STREAM, {"v": "1", "request_id": "x"})
    await redis.xadd(REQUEST_STREAM, {**event(2), "unknown_field": "ignored"})
    await drain(c)
    assert [r.request_id for r in await rows(sessions)] == ["req-2"]
    assert (await redis.xpending(REQUEST_STREAM, CONSUMER_GROUP))["pending"] == 0
