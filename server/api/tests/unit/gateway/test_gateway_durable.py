"""Durable ledger state (`gateway/durable.py`): cooldown signals persisted to `cooldowns`, empty-output counted,
rehydration into redis-kc at start and after redis-kc came back empty (gateway-runtime "Durable ledger state
rehydrated from Postgres": the cooldown applies again before readiness; pins and reservations are not restored)."""

import uuid

import fakeredis
import pytest
from keyconnect_api.db.models import Account, Cooldown, User
from keyconnect_api.gateway import durable, signals
from keyconnect_plugin.events import Signal, SignalKind
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

NOW = 1_800_000_000_000
MIN = 60_000


@pytest.fixture
async def r():
    client = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def account(sessions) -> uuid.UUID:
    aid = uuid.uuid4()
    async with sessions() as s, s.begin():
        s.add(User(id="ana", username="ana", display_name="Ana"))
        await s.flush()
        s.add(
            Account(
                id=aid,
                owner_id="ana",
                provider_id="anthropic-claude",
                provider_version=1,
                family="anthropic",
                plan="subscription_window",
                label="Ana's Claude",
                provider_account_id="ana@example.com",
                status="active",
                limit_pct=60,
            )
        )
    return aid


def _cool(aid, until_ms: int, ts_ms: int = NOW, streak: int = 2) -> Signal:
    return Signal(
        SignalKind.COOLDOWN, str(aid), ts_ms, reason="5xx", until_ms=until_ms, streak_429=0, streak_5xx=streak
    )


async def _rows(sessions) -> list[Cooldown]:
    async with sessions() as s:
        return list((await s.execute(select(Cooldown))).scalars())


async def test_cooldown_signal_upserts_and_a_clear_deletes(sessions, account):
    await durable.persist_cooldown(sessions, _cool(account, NOW + 20 * MIN))
    [row] = await _rows(sessions)
    assert (row.reason, row.streak_5xx, int(row.until.timestamp() * 1000)) == ("5xx", 2, NOW + 20 * MIN)
    await durable.persist_cooldown(sessions, _cool(account, NOW + 30 * MIN, ts_ms=NOW + 1000, streak=3))
    [row] = await _rows(sessions)
    assert row.streak_5xx == 3
    # a redelivered older signal never overwrites the newer state
    await durable.persist_cooldown(sessions, _cool(account, NOW + 5 * MIN, ts_ms=NOW - 1000, streak=1))
    [row] = await _rows(sessions)
    assert row.streak_5xx == 3
    await durable.persist_cooldown(sessions, _cool(account, 0, ts_ms=NOW + 2000, streak=0))
    assert await _rows(sessions) == []


async def test_registered_handlers_drop_unknown_accounts_and_count_empty_output(sessions):
    durable.register(sessions)
    try:
        await signals._handlers["cooldown"](_cool(uuid.uuid4(), NOW + MIN))  # FK miss: dropped, no raise
        await signals._handlers["cooldown"](Signal(SignalKind.COOLDOWN, "not-a-uuid", NOW, until_ms=NOW + MIN))
        before = durable.EMPTY_OUTPUT["a1"]
        await signals._handlers["empty_output"](Signal(SignalKind.EMPTY_OUTPUT, "a1", NOW, request_id="r1"))
        assert durable.EMPTY_OUTPUT["a1"] == before + 1
    finally:
        signals.unregister("cooldown")
        signals.unregister("empty_output")
    assert await _rows(sessions) == []


async def test_rehydrate_restores_running_cooldowns_without_overwriting_live_ones(r, sessions, account):
    other = uuid.uuid4()
    async with sessions() as s, s.begin():
        s.add(
            Account(
                id=other,
                owner_id="ana",
                provider_id="openai-chatgpt",
                provider_version=1,
                family="openai",
                plan="subscription_window",
                label="x",
                provider_account_id="x",
                status="active",
            )
        )
    await durable.persist_cooldown(sessions, _cool(account, NOW + 20 * MIN))
    await durable.persist_cooldown(sessions, _cool(other, NOW - MIN))  # already over
    assert await durable.rehydrate_cooldowns(r, sessions, NOW) == 1
    h = await r.hgetall(keys.cooldown(account_id=str(account)))
    assert (int(h["until_ms"]), h["reason"], h["streak_5xx"]) == (NOW + 20 * MIN, "5xx", "2")
    assert await r.ttl(keys.cooldown(account_id=str(account))) > 0
    assert not await r.exists(keys.cooldown(account_id=str(other)))
    await r.hset(keys.cooldown(account_id=str(account)), "until_ms", NOW + 40 * MIN)
    assert await durable.rehydrate_cooldowns(r, sessions, NOW) == 0
    assert int(await r.hget(keys.cooldown(account_id=str(account)), "until_ms")) == NOW + 40 * MIN


async def test_redis_kc_back_empty_rehydrates_gate_state_before_ready(r, sessions, account):
    sharing_calls: list[bool] = []

    async def sharing() -> int:
        sharing_calls.append(await r.exists(keys.mirror_ready()) == 1)
        return 1

    await durable.persist_cooldown(sessions, _cool(account, NOW + 20 * MIN))
    await r.set(keys.mirror_ready(), "1")
    assert await durable.watch_step(r, sessions, NOW, sharing=sharing) is None  # ledger intact: nothing to do
    await r.flushall()  # redis-kc restarted empty
    out = await durable.watch_step(r, sessions, NOW, sharing=sharing)
    assert out is not None and out["cooldowns"] == 1 and out["accounts"] == 1
    assert sharing_calls == [False]  # gifts and queues were back before readiness
    assert await r.exists(keys.mirror_ready())
    assert int(await r.hget(keys.cooldown(account_id=str(account)), "until_ms")) == NOW + 20 * MIN
    acct = await r.hgetall(keys.account(account_id=str(account)))
    assert acct["limit_pct"] == "60" and acct["status"] == "active"
    assert [k async for k in r.scan_iter(match="kc:pin:*")] == []  # pins are never restored
