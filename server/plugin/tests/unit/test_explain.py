"""L1: `routing.explain` is `decide` with a trace (change group-admins-and-admin-plugin D9, admin-plugin "Route
explainer"): the same choice or refusal, a per-item trace with reasons and sort values, and no ledger writes."""

import json

from keyconnect_plugin import routing, state
from keyconnect_plugin.ledger import keys

CLAUDE = "anthropic/claude-sonnet-4-5"
H = 3600_000


async def _snap(r, seed, user, model=CLAUDE):
    caller = await state.load_caller(r, user)
    deps = {d.removeprefix(keys.PREFIX + "deploy:") for d in await r.keys("kc:deploy:*")}
    return await state.load(r, caller, model, deps, "kh", "c1", seed.NOW), deps


async def _story(r, seed):
    await seed.user(r, "bob", "platform")
    await seed.user(r, "ben", "platform", queue=["own:BEN", "spare"])
    await seed.account(r, "JOHNNY", "johnny", "platform", [CLAUDE], limit=70, windows=(("weekly", 20.0),))
    await seed.account(r, "DEREK", "derek", "platform", [CLAUDE], limit=70, windows=(("weekly", 45.0),))
    await seed.account(r, "BEN", "ben", "platform", [CLAUDE], limit=60, windows=(("5h", 60.0),))
    await seed.account(r, "OFF", "mei", "platform", [CLAUDE], sharing=False)
    await r.hset(keys.window(account_id="JOHNNY", window="weekly"), "reset_ms", seed.NOW + 52 * H)
    await r.hset(keys.window(account_id="DEREK", window="weekly"), "reset_ms", seed.NOW + 6 * H)


async def test_explain_matches_decide_and_traces_the_spare_tokens(redis_kc, seed):
    await _story(redis_kc, seed)
    snap, deps = await _snap(redis_kc, seed, "bob")
    d, trace = routing.explain(snap, CLAUDE, deps, seed.NOW)
    assert d.choice.account.account_id == routing.decide(snap, CLAUDE, deps, seed.NOW).choice.account.account_id
    assert d.choice.account.account_id == "DEREK"
    spare = {t["account_id"]: t for t in trace if t["item"] == "spare"}
    assert spare["DEREK"]["ok"] and spare["DEREK"]["picked"]
    assert spare["DEREK"]["values"]["reset"] == seed.NOW + 6 * H
    assert spare["JOHNNY"]["ok"] and not spare["JOHNNY"]["picked"]
    assert spare["BEN"] == {**spare["BEN"], "ok": False, "reason": "no_room"}  # 5-hour window at the limit
    assert spare["OFF"]["reason"] == "not_shared"


async def test_explain_own_account_first(redis_kc, seed):
    await _story(redis_kc, seed)
    snap, deps = await _snap(redis_kc, seed, "ben")
    d, trace = routing.explain(snap, CLAUDE, deps, seed.NOW)
    assert d.choice.lane == "own" and trace[0] == {
        "item": "own:BEN",
        "account_id": "BEN",
        "ok": True,
        "reason": "owner",
    }


async def test_explain_refusal_and_no_side_effects(redis_kc, seed):
    await _story(redis_kc, seed)
    await redis_kc.set(
        keys.group_rules(group_id="platform"), json.dumps({"spareOrder": [{"key": "reset", "dir": "asc"}]})
    )
    for a in ("JOHNNY", "DEREK"):
        await redis_kc.hset(keys.window(account_id=a, window="weekly"), "used_pct", 70)
    before = {k: await redis_kc.dump(k) for k in sorted(await redis_kc.keys("*"))}
    snap, deps = await _snap(redis_kc, seed, "bob")
    d, trace = routing.explain(snap, CLAUDE, deps, seed.NOW)
    assert d.refusal.code == "keyconnect_no_room"
    assert d.refusal.retry_after_s == routing.decide(snap, CLAUDE, deps, seed.NOW).refusal.retry_after_s
    assert all(not t["ok"] for t in trace)
    after = {k: await redis_kc.dump(k) for k in sorted(await redis_kc.keys("*"))}
    assert after == before  # no reservation, pin, active-set entry or event
