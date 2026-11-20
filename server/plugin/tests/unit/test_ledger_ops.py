"""L1: ledger Lua ops (reservations, cooldowns, windows, pins, mirror) on an in-memory redis-kc."""

import json

import pytest
from keyconnect_plugin.ledger import keys

T0 = 1_700_000_000_000
S = 1000
MIN = 60 * S


async def test_reserve_is_idempotent_per_request_and_account(ledger, redis_kc):
    # spec: Reservation lifecycle "Strategy called twice for one request"
    assert await ledger.reserve("req-42", "A", "priya", "spare", 0.5, "pct", T0)
    assert not await ledger.reserve("req-42", "A", "priya", "spare", 0.5, "pct", T0)
    assert await redis_kc.hlen(keys.account_reservations(account_id="A")) == 1
    assert await redis_kc.hget(keys.inflight(account_id="A"), "priya") == "1"


async def test_reserve_on_another_account_releases_the_first(ledger, redis_kc):
    # 7.64 (X229) logic: one reservation per request and account
    await ledger.reserve("r1", "A", "priya", "spare", 0.5, "pct", T0)
    assert await ledger.reserve("r1", "B", "priya", "spare", 0.5, "pct", T0)
    assert await redis_kc.hlen(keys.account_reservations(account_id="A")) == 0
    assert await redis_kc.hget(keys.inflight(account_id="A"), "priya") is None
    assert await redis_kc.hlen(keys.account_reservations(account_id="B")) == 1
    assert await redis_kc.zrange(keys.reservation_expiry(), 0, -1) == ["r1@B"]


async def test_reserve_refuses_when_holds_grew_past_the_slack(ledger, redis_kc):
    # 7.52 (P201) atomic check-and-reserve: holds written after the decision's read count against its slack
    from keyconnect_plugin.ledger.ops import RoomTaken

    await ledger.reserve("r1", "A", "maya", "spare", 0.5, "pct", T0)
    await ledger.reserve("r2", "A", "omar", "spare", 0.5, "pct", T0)
    # decided on a snapshot that held 0.5: 0.5 more fits a slack of 0.5, a slack of 0.4 does not
    with pytest.raises(RoomTaken):
        await ledger.reserve("r3", "A", "priya", "spare", 0.5, "pct", T0, base_held=0.5, slack=0.4)
    assert await redis_kc.hlen(keys.account_reservations(account_id="A")) == 2
    assert await ledger.reserve("r3", "A", "priya", "spare", 0.5, "pct", T0, base_held=0.5, slack=0.5)
    # expired holds do not count
    assert await ledger.reserve("r4", "A", "lee", "spare", 0.5, "pct", T0 + 10 * MIN, base_held=0.0, slack=0.0)


async def test_reserve_refuses_a_slot_over_the_callers_share(ledger, redis_kc):
    # 7.55 (P206): concurrent decisions of one person (several requests, two replicas) each saw 1 slot held; the
    # reserve re-checks the caller's in-flight count against their share atomically
    from keyconnect_plugin.ledger.ops import RoomTaken

    assert await ledger.reserve("r1", "X", "u1", "spare", 1, "slot", T0, user_cap=2)
    assert await ledger.reserve("r2", "X", "u1", "spare", 1, "slot", T0, user_cap=2)
    with pytest.raises(RoomTaken):
        await ledger.reserve("r3", "X", "u1", "spare", 1, "slot", T0, user_cap=2)
    assert await redis_kc.hget(keys.inflight(account_id="X"), "u1") == "2"
    assert await ledger.reserve("r3", "X", "u2", "spare", 1, "slot", T0, user_cap=2)  # per person
    assert await ledger.reserve("r4", "X", "u1", "own", 1, "slot", T0)  # no cap: unchanged
    await ledger.release("r1", "X")
    assert await ledger.reserve("r5", "X", "u1", "spare", 1, "slot", T0, user_cap=3)


async def test_release_and_settle(ledger, redis_kc):
    await ledger.reserve("r1", "A", "priya", "gift:g1", 0.6, "usd", T0)
    assert await ledger.settle("r1", "A", "priya", "openai/gpt-5", "g1", T0 + S, 0.0, 0.42, 1000, 0.42)
    assert await redis_kc.zrange(keys.spend(account_id="A"), 0, -1) == ["r1|0.42"]
    assert await redis_kc.zrange(keys.gift_spend(gift_id="g1"), 0, -1) == ["r1|0.42"]
    assert await redis_kc.lrange(keys.cost_history(user_id="priya", model="openai/gpt-5"), 0, -1) == ["1000|0.42"]
    assert await redis_kc.hlen(keys.account_reservations(account_id="A")) == 0
    # runs once per request id
    assert not await ledger.settle("r1", "A", "priya", "openai/gpt-5", "g1", T0 + S, 0.0, 0.42, 1000, 0.42)
    assert await redis_kc.llen(keys.cost_history(user_id="priya", model="openai/gpt-5")) == 1
    await ledger.reserve("r2", "A", "priya", "spare", 0.5, "pct", T0)
    assert await ledger.release("r2", "A")
    assert not await ledger.release("r2", "A")
    assert await redis_kc.hget(keys.inflight(account_id="A"), "priya") is None


async def test_cost_history_keeps_last_20(ledger, redis_kc):
    for i in range(21):
        await ledger.settle(f"r{i}", "A", "priya", "m", None, T0, 0.0, 0.0, i, 0.0)
    hist = await redis_kc.lrange(keys.cost_history(user_id="priya", model="m"), 0, -1)
    assert len(hist) == 20 and "0|0" not in hist


async def test_heartbeat_and_reaper(ledger, redis_kc):
    # 7.25 (E253) ledger half: expiry 10 min after the last heartbeat; reaper releases it
    await ledger.reserve("r1", "A", "priya", "spare", 0.5, "pct", T0)
    assert await ledger.heartbeat("r1", "A", T0 + 2 * MIN)
    assert await ledger.reap(T0 + 11 * MIN) == 0  # renewed to T0+12 min
    assert await ledger.reap(T0 + 12 * MIN + 1) == 1
    assert await redis_kc.hlen(keys.account_reservations(account_id="A")) == 0
    assert await redis_kc.exists(keys.reservation(request_id="r1")) == 0
    assert not await ledger.heartbeat("r1", "A", T0 + 13 * MIN)


# ------------------------------------------------------------------ cooldowns (3.25, 3.26, 3.62-3.64)
async def _durations(ledger, events, account="A"):
    out = []
    for at, reason in events:
        out.append((await ledger.cooldown(account, at, reason) - at) // S)
    return out


async def test_cooldown_doubling_and_caps(ledger):
    # 3.26 (E128)
    assert await _durations(ledger, [(T0 + i, "429") for i in range(6)]) == [60, 120, 240, 480, 900, 900]
    assert await _durations(ledger, [(T0 + i, "5xx") for i in range(6)], "B") == [30, 60, 120, 240, 300, 300]


async def test_cooldown_429_reset_clamped_to_31_days(ledger):
    # 3.25 (E127) ledger half (the anomaly log is the hook's)
    day = 86400 * S
    assert await ledger.cooldown("A", T0, "429", T0 + 31 * day) == T0 + 31 * day
    assert await ledger.cooldown("B", T0, "429", T0 + 31 * day + S) == T0 + 31 * day


async def test_success_resets_the_streak(ledger):
    # 3.62 (E1003)
    assert await _durations(ledger, [(T0, "429"), (T0 + 1, "429")]) == [60, 120]
    assert await ledger.cooldown_clear("A", T0 + 2)
    assert await _durations(ledger, [(T0 + 3, "429")]) == [60]


@pytest.mark.parametrize(
    ("reason", "first", "gap_keep", "gap_reset", "kept", "fresh"),
    [("5xx", 60, 4 * MIN + 59 * S, 5 * MIN + S, 120, 30), ("429", 120, 14 * MIN + 59 * S, 15 * MIN + S, 240, 60)],
)
async def test_quiet_period_resets_the_streak(redis_kc, reason, first, gap_keep, gap_reset, kept, fresh):
    # 3.63 (E1004)
    from keyconnect_plugin.ledger.ops import Ledger

    for gap, want in ((gap_keep, kept), (gap_reset, fresh)):
        await redis_kc.flushall()
        lg = Ledger(redis_kc)
        streak = 2
        await redis_kc.hset(
            keys.cooldown(account_id="A"),
            mapping={
                f"streak_{'429' if reason == '429' else '5xx'}": streak,
                f"last_{'429' if reason == '429' else '5xx'}_ms": T0,
                "until_ms": T0 + first * S,
            },
        )
        assert (await lg.cooldown("A", T0 + gap, reason) - (T0 + gap)) // S == want


async def test_separate_streaks(ledger):
    # 3.64 (E1005)
    assert await _durations(ledger, [(T0, "5xx"), (T0 + 1, "5xx"), (T0 + 2, "429"), (T0 + 3, "5xx")]) == [
        30,
        60,
        60,
        120,
    ]


async def test_clear_keeps_a_provider_reset(ledger, redis_kc):
    await ledger.cooldown("A", T0, "429", T0 + 50 * MIN)
    await ledger.cooldown_clear("A", T0 + MIN)
    assert int(await redis_kc.hget(keys.cooldown(account_id="A"), "until_ms")) == T0 + 50 * MIN


# ------------------------------------------------------------------ per-(account, model) refusal cooldowns
M5, M4 = "anthropic/claude-haiku-5-5", "anthropic/claude-haiku-4-5"


async def _model_durations(ledger, events):
    return [
        (await ledger.cooldown_model("A", at, model, 0, 429, "rate_limit_error", "Error") - at) // S
        for at, model in events
    ]


async def test_model_cooldown_doubling_capped_per_model(ledger, redis_kc):
    assert await _model_durations(ledger, [(T0 + i, M5) for i in range(6)]) == [30, 60, 120, 240, 300, 300]
    assert await _model_durations(ledger, [(T0 + 10, M4)]) == [30]  # another model has its own streak
    stored = json.loads(await redis_kc.hget(keys.cooldown_model(account_id="A"), M5))
    assert (stored["status"], stored["type"], stored["message"], stored["streak"]) == (
        429,
        "rate_limit_error",
        "Error",
        6,
    )
    assert await redis_kc.exists(keys.cooldown(account_id="A")) == 0  # the account itself is not cooled down
    assert 0 < await redis_kc.ttl(keys.cooldown_model(account_id="A")) <= 600


async def test_model_cooldown_retry_after_clamped_and_quiet_reset(ledger, redis_kc):
    assert await ledger.cooldown_model("A", T0, M5, 90 * S, 429, "t", "m") == T0 + 90 * S
    assert await ledger.cooldown_model("A", T0, M4, 3600 * S, 429, "t", "m") == T0 + 300 * S
    # a quiet period longer than the cap resets the streak; the expired field of the other model is pruned
    later = T0 + 3600 * S + 6 * MIN
    assert await _model_durations(ledger, [(later, M5)]) == [30]
    assert list(await redis_kc.hgetall(keys.cooldown_model(account_id="A"))) == [M5]


# ------------------------------------------------------------------ windows and tokens per percent (7.47)
async def test_observed_rate_ignores_zero_and_reset_deltas(ledger, redis_kc):
    tpp = keys.tokens_per_pct(account_id="A", window="5h")
    await ledger.observe_window("A", "5h", 10.0, T0, "header", T0, 18000, 0)
    await ledger.observe_window("A", "5h", 12.0, T0, "header", T0 + 1, 18000, 40_000)
    assert float(await redis_kc.hget(tpp, "rate")) == 20_000
    await ledger.observe_window("A", "5h", 12.0, T0, "header", T0 + 2, 18000, 5_000)  # delta 0
    assert float(await redis_kc.hget(tpp, "rate")) == 20_000
    await ledger.observe_window("A", "5h", 3.0, T0, "header", T0 + 4, 18000, 5_000)  # window reset: -9
    assert float(await redis_kc.hget(tpp, "rate")) == 20_000
    # new account whose first delta is 0: no rate (estimate keeps the 0.5% default)
    await ledger.observe_window("B", "5h", 4.0, T0, "header", T0, 18000, 0)
    await ledger.observe_window("B", "5h", 4.0, T0, "header", T0 + 1, 18000, 9_000)
    assert await redis_kc.hget(keys.tokens_per_pct(account_id="B", window="5h"), "rate") is None


async def test_older_snapshot_is_ignored(ledger, redis_kc):
    assert await ledger.observe_window("A", "7d", 40.0, T0, "endpoint", T0 + 10, 604800)
    assert not await ledger.observe_window("A", "7d", 30.0, T0, "header", T0 + 5, 604800)
    assert await redis_kc.hget(keys.window(account_id="A", window="7d"), "used_pct") == "40"
    assert await redis_kc.smembers(keys.account_windows(account_id="A")) == {"7d"}


# ------------------------------------------------------------------ pins and mirror
async def test_pin_moves_between_accounts(ledger, redis_kc):
    assert await ledger.pin("kh", "cv", "A", "m", T0)
    assert await ledger.pin("kh", "cv", "B", "m", T0 + 1)
    assert await redis_kc.zcard(keys.account_pins(account_id="A")) == 0
    assert await redis_kc.zrange(keys.account_pins(account_id="B"), 0, -1) == ["kh:cv"]
    assert await ledger.unpin("kh", "cv", "B")
    assert await redis_kc.exists(keys.pin(key_hash="kh", conv_hash="cv")) == 0


async def test_mirror_apply_is_atomic(ledger, redis_kc):
    v = await ledger.mirror_apply(
        [["HSET", "kc:user:ben", "group_id", "platform"], ["SADD", "kc:group:platform:members", "ben"]]
    )
    assert v == 1 and await redis_kc.hget("kc:user:ben", "group_id") == "platform"
    with pytest.raises(Exception, match="not allowed"):
        await ledger.mirror_apply([["HSET", "kc:user:ana", "group_id", "x"], ["FLUSHALL", "kc:user:ana"]])
    assert await redis_kc.exists("kc:user:ana") == 0
    assert await redis_kc.get(keys.mirror_version()) == "1"
