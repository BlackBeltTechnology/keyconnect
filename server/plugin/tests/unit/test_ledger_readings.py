"""Accounts without quota headers (Z.ai, Kimi, Gemini; change shared-plans-and-litellm-1-116, D1a to D1c; test-plan
4, 6, 7): a finished request counts by estimate, a reading replaces the estimates by its measured increase, reset
times that move, windows that disappear."""

import asyncio
import random

import pytest
from keyconnect_plugin.ledger import keys

T0 = 1_700_000_000_000
MIN, H = 60_000, 3_600_000
RESET = T0 + 5 * H
DATA, WEB = "shared:data", "shared:web"


@pytest.fixture
async def zai(redis_kc):
    await redis_kc.hset(keys.account(account_id="Z"), mapping={"plan": "subscription_window", "shared_all": "1"})


@pytest.fixture
def world(ledger, redis_kc, zai):
    return World(ledger, redis_kc)


class World:
    def __init__(self, ledger, r):
        self.ledger, self.r, self.n = ledger, r, 0

    async def read(self, used, t, reset=RESET, asked=None, window="5h", length=18000):
        return await self.ledger.observe_window("Z", window, used, reset, "endpoint", t, length, asked_ms=asked)

    async def settle(self, lane, tokens, t, rid=None):
        self.n += 1
        rid = rid or f"r{self.n}"
        group = lane.partition(":")[2] if lane.startswith("shared:") else None
        return await self.ledger.settle(rid, "Z", "u", "m", None, t, 0.5, 0.0, tokens, 0.0, group, lane_field=lane)

    async def window(self, name="5h"):
        return await self.r.hgetall(keys.window(account_id="Z", window=name))

    async def used(self, name="5h"):
        return float((await self.window(name))["used_pct"])

    async def lanes(self, name="5h"):
        reset = (await self.window(name))["reset_ms"]
        raw = await self.r.hgetall(keys.attribution(account_id="Z", window=name, reset_ms=reset))
        return {k: round(float(v), 4) for k, v in raw.items()}

    async def rate(self, name="5h"):
        v = await self.r.hget(keys.tokens_per_pct(account_id="Z", window=name), "rate")
        return None if v is None else float(v)


# ---------------------------------------------------------------- estimates and readings (test-plan 6)
async def test_a_request_counts_at_once_and_the_reading_divides_by_tokens(world):
    await world.read(0, T0)
    assert await world.settle(DATA, 90_000, T0 + 1) == 2  # attributed here, not by the hook
    assert await world.settle(WEB, 10_000, T0 + 2)
    assert await world.used() == 1.0 and await world.lanes() == {DATA: 0.5, WEB: 0.5}  # 0.5% each before a rate
    await world.read(20, T0 + 15 * MIN)
    assert await world.lanes() == {DATA: 18, WEB: 2} and await world.used() == 20
    assert await world.rate() == 5000
    await world.settle(DATA, 10_000, T0 + 16 * MIN)  # 2% at the measured rate
    assert await world.used() == 22 and await world.lanes() == {DATA: 20, WEB: 2}


async def test_each_window_has_its_own_rate(world):
    await world.read(0, T0)
    await world.read(0, T0, window="7d", length=604_800)
    await world.settle(DATA, 10_000, T0 + 1)
    await world.read(10, T0 + 2)
    await world.read(1, T0 + 2, window="7d", length=604_800)
    await world.settle(DATA, 10_000, T0 + 3)
    assert await world.used() == 20 and await world.used("7d") == 2


async def test_use_outside_keyconnect(world):
    await world.read(5, T0)
    assert await world.lanes() == {}  # used before it was connected
    await world.read(25, T0 + 1)
    assert await world.lanes() == {} and await world.rate() is None  # nobody here sent anything
    await world.settle(DATA, 100, T0 + 2)
    await world.read(30, T0 + 3)
    assert await world.lanes() == {DATA: 5}  # charged to who sent something meanwhile


async def test_a_reading_without_an_increase_keeps_the_tokens_for_the_next(world):
    """Whole percents: small requests over several readings are divided once the number moves."""
    await world.read(10, T0)
    await world.settle(DATA, 300, T0 + 1)
    await world.read(10, T0 + 2)
    assert await world.used() == 10 and await world.lanes() == {}  # the estimate is replaced by +0
    await world.settle(WEB, 100, T0 + 3)
    await world.read(10, T0 + 4)
    await world.read(11, T0 + 5)
    assert await world.lanes() == {DATA: 0.75, WEB: 0.25}


async def test_a_rate_nobody_can_use_is_forgotten(world):
    """A tiny request next to outside use measures a rate that closes the plan to everybody: with no request there
    would never be another measure."""
    await world.read(10, T0)
    await world.settle(DATA, 30, T0 + 1)
    await world.read(11, T0 + 2)
    assert await world.rate() == 30
    await world.read(11, T0 + 15 * MIN)
    assert await world.rate() is None


async def test_a_request_finished_while_the_reading_ran_is_not_lost(world):
    await world.read(0, T0)
    await world.settle(DATA, 1000, T0 + 1)
    await world.settle(WEB, 1000, T0 + 500)  # after the provider was asked
    await world.read(10, T0 + 1000, asked=T0 + 100)
    assert await world.lanes() == {DATA: 10, WEB: 0.5} and await world.used() == 10.5
    await world.read(12, T0 + 2000)
    assert await world.lanes() == {DATA: 10, WEB: 2}


async def test_an_older_reading_and_a_second_settle_change_nothing(world):
    await world.read(10, T0 + 10, asked=T0 + 9)
    assert not await world.read(5, T0 + 11, asked=T0 + 8)
    assert not await world.read(5, T0 + 5)
    await world.settle(DATA, 1, T0 + 20, rid="same")
    assert not await world.settle(DATA, 1, T0 + 21, rid="same")
    assert await world.used() == 10.5


async def test_estimates_stop_at_100(world):
    await world.read(99.8, T0)
    await world.settle(DATA, 1, T0 + 1)
    assert await world.used() == 100 and await world.lanes() == {DATA: 0.2}
    await world.read(99.9, T0 + 5, asked=T0)
    assert await world.used() == 100 and await world.lanes() == {DATA: 0.1}


@pytest.mark.parametrize("seed", range(20))
async def test_lanes_never_add_up_to_more_than_used(world, seed):
    rnd = random.Random(seed)
    t, used = T0, 0.0
    await world.read(0, t)
    for _ in range(60):
        t += rnd.randint(1, 5 * MIN)
        if rnd.random() < 0.7:
            await world.settle(rnd.choice([DATA, WEB, "own", "gift:g"]), rnd.choice([0, 5, 900, 80_000]), t)
        else:
            used = rnd.choice([used, min(100, used + rnd.random() * 30), rnd.random() * 100])
            await world.read(used, t, reset=t + 5 * H, asked=t - rnd.randint(0, 3 * MIN))
        lanes = await world.lanes()
        assert min(lanes.values(), default=0) >= 0
        assert sum(lanes.values()) <= await world.used() + 1e-3 <= 100.001


async def test_replicas_settling_while_readings_land(world):
    """Whatever the order, every request is measured by exactly one increase."""
    await world.read(0, T0)
    jobs = [world.settle(DATA if i % 2 else WEB, 100, T0 + i, rid=f"c{i}") for i in range(100)]
    jobs += [world.read(0, T0 + 100 + i, asked=T0 + 10 * i) for i in range(10)]
    random.Random(1).shuffle(jobs)
    await asyncio.gather(*jobs)
    await world.read(50, T0 + 200)
    assert await world.lanes() == {DATA: 25, WEB: 25} and await world.used() == 50


# ---------------------------------------------------------------- moving resets (test-plan 4)
async def test_reset_kept_while_it_lies_ahead(world):
    await world.read(10, T0, reset=T0 + 5 * H)
    await world.settle(DATA, 100, T0 + 1)
    await world.read(12, T0 + 5 * MIN, reset=T0 + 5 * MIN + 5 * H)
    assert int((await world.window())["reset_ms"]) == T0 + 5 * H and await world.lanes() == {DATA: 2}


async def test_reset_passed_without_a_drop_carries_the_use(world):
    await world.read(10, T0, reset=T0 + H)
    await world.settle(DATA, 100, T0 + 1)
    await world.read(12, T0 + 2, reset=T0 + H)
    await world.settle(WEB, 100, T0 + 3)
    await world.read(13, T0 + H, reset=T0 + 6 * H)
    assert int((await world.window())["reset_ms"]) == T0 + 6 * H and await world.lanes() == {DATA: 2, WEB: 1}


@pytest.mark.parametrize("reset", [RESET, RESET + H])
async def test_a_drop_below_the_last_reading_is_a_reset(world, reset):
    await world.read(10, T0)
    await world.settle(DATA, 100, T0 + 1)
    await world.read(40, T0 + 2)
    await world.settle(WEB, 300, T0 + 3)
    await world.settle(DATA, 100, T0 + 4)
    await world.read(4, T0 + 5, reset=reset)
    assert await world.lanes() == {WEB: 3, DATA: 1} and await world.used() == 4
    assert int((await world.window())["reset_ms"]) == reset
    assert await world.rate() == pytest.approx(100 / 30)  # the tokens before the reset say nothing about the rate


async def test_a_small_drop_before_the_reset_keeps_every_lane(world):
    """The provider corrected itself: a cap must not start anew."""
    await world.read(0, T0)
    await world.settle(DATA, 300, T0 + 1)
    await world.settle(WEB, 100, T0 + 2)
    await world.read(40, T0 + 3)
    await world.read(38, T0 + 4)
    assert await world.lanes() == {DATA: 28.5, WEB: 9.5} and await world.used() == 38
    await world.settle(WEB, 100, T0 + 5)
    await world.read(41, T0 + 6)
    assert await world.lanes() == {DATA: 28.5, WEB: 12.5}


async def test_any_drop_after_the_reset_time_is_a_reset(world):
    await world.read(10, T0, reset=T0 + H)
    await world.settle(DATA, 100, T0 + 1)
    await world.read(40, T0 + 2, reset=T0 + H)
    await world.read(39, T0 + H + 1, reset=T0 + 6 * H)
    assert await world.lanes() == {}


async def test_below_an_estimate_only_is_no_reset(world):
    await world.read(10, T0)
    await world.settle(DATA, 100, T0 + 1)
    await world.read(11, T0 + 2)
    for i in range(4):
        await world.settle(WEB, 1, T0 + 3 + i)
    before = await world.used()
    assert before > 11
    await world.read(11, T0 + 10, reset=RESET + H)
    assert await world.used() == 11 < before
    assert await world.lanes() == {DATA: 1} and int((await world.window())["reset_ms"]) == RESET


# ---------------------------------------------------------------- windows that disappear (test-plan 7)
async def test_forget_window(world, ledger, redis_kc):
    await world.read(10, T0, window="7d", length=604_800)
    await world.read(10, T0)
    await world.settle(DATA, 5, T0 + 1)
    assert not await ledger.forget_window("Z", "7d", T0 - 1)  # an older answer
    assert await ledger.forget_window("Z", "7d", T0 + 2)
    assert await redis_kc.smembers(keys.account_windows(account_id="Z")) == {"5h"}
    assert await redis_kc.keys("kc:*:Z:7d*") == []


# ---------------------------------------------------------------- accounts with headers, and Copilot, as before
@pytest.mark.parametrize(
    "head",
    [
        {"plan": "subscription_window", "quota_headers": "anthropic_unified"},
        {"plan": "subscription_requests"},
        {},
    ],
)
async def test_other_accounts_keep_their_rule(world, redis_kc, head):
    await redis_kc.delete(keys.account(account_id="Z"))
    if head:
        await redis_kc.hset(keys.account(account_id="Z"), mapping=head)
    await world.read(10, T0)
    assert await world.settle(DATA, 100, T0 + 1) == 1
    assert await world.used() == 10 and await world.lanes() == {}
    await world.read(4, T0 + 2, reset=RESET + 1)
    want = {"used_pct": "4", "reset_ms": str(RESET + 1), "source": "endpoint", "observed_ms": str(T0 + 2)}
    assert await world.window() == {**want, "length_s": "18000"}
    assert await redis_kc.keys("kc:pend:*") == []


async def test_a_window_from_headers_is_not_estimated(world, ledger):
    await ledger.observe_window("Z", "5h", 10, RESET, "header", T0, 18000)
    assert await world.settle(DATA, 100, T0 + 1) == 1 and await world.used() == 10
