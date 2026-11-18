"""L1: the strategy's redis-kc view (`state.load`) in one round trip (routing latency budget, 3.77 / 7.56)."""

from keyconnect_plugin import quota as q
from keyconnect_plugin import state
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.routing import Snapshot

M = "anthropic/claude-sonnet-4-5"


async def _seed(r, seed):
    now, h = seed.NOW, seed.H
    await seed.user(r, "maya", "g1", queue=["own:A", "gift:G1", "spare"])
    await seed.account(r, "A", "maya", "g1", [M], windows=(("5h", 10.0), ("7d", 40.0)), multipliers='{"m": 2}')
    await seed.account(
        r, "B", "omar", "g1", [M], plan="metered", leftovers="1", weekly_budget_usd="50", parallel_limit="3"
    )
    await seed.account(r, "C", "omar", "g1", [M], deployment_id="dep-elsewhere")  # not a candidate deployment
    await r.sadd(keys.group_accounts(group_id="g1"), "GHOST")  # listed, no hash
    await r.hset(keys.tokens_per_pct(account_id="A", window="5h"), "rate", "1234.5")
    await r.hset(keys.cooldown(account_id="B"), mapping={"until_ms": now + 5000, "streak": 2})
    await r.hset(
        keys.account_reservations(account_id="B"),
        mapping={"r1": f"omar|own|1.5|{now + 1000}", "r2": f"maya|spare|2|{now - 1}"},  # r2 expired
    )
    await r.hset(keys.inflight(account_id="B"), mapping={"omar": 1, "maya": 2})
    await r.zadd(keys.active(account_id="B"), {"maya": now - 1000, "old": now - q.ACTIVE_MS - 1})
    await r.zadd(keys.account_pins(account_id="B"), {"p1": now + 10, "p2": now - 10})
    await r.zadd(keys.spend(account_id="B"), {"x|0.25": now - 5, "y|0.5": now - 10, "z|9": now - q.WEEK_MS})
    await r.zadd(keys.spend(account_id="A"), {"a|7": now - 5})  # percent plan: spend never read (O(requests))
    await r.sadd(keys.account_gifts(account_id="B"), "G1", "G2")  # G2 has no hash
    await r.hset(
        keys.gift(gift_id="G1"),
        mapping={"receiver": "maya", "amount": "20", "status": "active", "ends_ms": "0", "approved_ms": "7"},
    )
    await r.zadd(keys.gift_spend(gift_id="G1"), {"s1|0.1": now - 5, "s2|0.2": now - 6})
    reset = now + 2 * h
    await r.hset(keys.attribution(account_id="B", window="5h", reset_ms=reset), "gift:G1", "3.5")
    await r.hset(keys.pin(key_hash="kh", conv_hash="c1"), "account_id", "B")
    await r.rpush(keys.cost_history(user_id="maya", model=M), "10|0.01", "20|0.02")


async def test_view_is_one_round_trip_and_complete(redis_kc, seed):
    await _seed(redis_kc, seed)
    now, reset = seed.NOW, seed.NOW + 2 * seed.H
    caller = await state.load_caller(redis_kc, "maya")
    await state.load(redis_kc, caller, M, {"dep-A"}, "kh", "c1", now)  # script loaded on first use
    calls: list[str] = []
    real = redis_kc.execute_command

    async def counting(*a, **kw):
        calls.append(str(a[0]))
        return await real(*a, **kw)

    redis_kc.execute_command = counting
    pipeline = redis_kc.pipeline
    redis_kc.pipeline = lambda *a, **kw: calls.append("pipeline") or pipeline(*a, **kw)
    snap = await state.load(redis_kc, caller, M, {"dep-A", "dep-B"}, "kh", "c1", now)
    assert calls == ["EVALSHA"], calls

    w = q.Window("5h", 10.0, reset, now, 18000)
    a = q.Account(
        "A", "maya", "g1", "subscription_window", "anthropic", deployment_id="dep-A", models=frozenset({M}),
        sharing=True, limit_pct=60.0, multipliers={"m": 2.0},
        windows=(q.Window("5h", 10.0, reset, now, 18000, rate=1234.5), q.Window("7d", 40.0, reset, now, 18000)),
    )  # fmt: skip
    b = q.Account(
        "B", "omar", "g1", "metered", "anthropic", deployment_id="dep-B", models=frozenset({M}),
        sharing=True, limit_pct=60.0, leftovers=True, weekly_budget_usd=50.0, parallel_limit=3,
        cooldown_until_ms=now + 5000, windows=(w,), holds=(q.Hold("omar", "own", 1.5),),
        gifts=(q.Gift("G1", "maya", 20.0, approved_ms=7, used_pct={"5h": 3.5}, spend_7d=0.1 + 0.2),),
        spend_7d=0.5 + 0.25, active={"maya": now - 1000}, inflight={"omar": 1, "maya": 2}, pins=1,
    )  # fmt: skip
    queue = ("own:A", "gift:G1", "spare")
    assert snap == Snapshot("maya", "g1", {"A": a, "B": b}, queue, "B", (10.0, 20.0), (0.01, 0.02), M)


async def test_view_of_an_empty_group(redis_kc, seed):
    await seed.user(redis_kc, "solo", "g9")
    caller = await state.load_caller(redis_kc, "solo")
    snap = await state.load(redis_kc, caller, M, {"dep-A"}, "kh", "c1", seed.NOW)
    assert snap == Snapshot("solo", "g9", {}, (), None, (), (), M)
