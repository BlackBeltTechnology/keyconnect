"""L1: routing decision over the redis-kc view (group isolation, allow-list, queue, pins, families, errors)."""

import pytest
from keyconnect_plugin import convkey, routing, state
from keyconnect_plugin.ledger import keys

CLAUDE = "anthropic/claude-sonnet-4-5"


async def route(r, seed, user, model=CLAUDE, deployments=None, conv="c1", key_hash="kh", now=None, degraded=False):
    now = now or seed.NOW
    caller = await state.load_caller(r, user)
    deployments = deployments or {d.removeprefix(keys.PREFIX + "deploy:") for d in await r.keys("kc:deploy:*")}
    snap = await state.load(r, caller, model, deployments, key_hash, conv, now)
    return routing.decide(snap, model, deployments, now, degraded=degraded)


async def test_group_isolation(redis_kc, seed):
    # gateway-runtime "Group isolation in the strategy", 3.12 logic: only the caller's group is considered
    await seed.user(redis_kc, "ben", "platform")
    await seed.account(redis_kc, "cara-acct", "cara", "research", [CLAUDE])
    d = await route(redis_kc, seed, "ben")
    assert d.choice is None and d.refusal.status == 404 and d.refusal.code == "keyconnect_model_not_available"


async def test_key_team_ignored_membership_decides(redis_kc, seed):
    # gateway-runtime "Key team differs from membership": membership in redis-kc puts Ana in "data"
    await seed.user(redis_kc, "ana", "data")
    await seed.account(redis_kc, "P", "zed", "platform", [CLAUDE])
    await seed.account(redis_kc, "D", "yan", "data", [CLAUDE])
    d = await route(redis_kc, seed, "ana")
    assert d.choice.account.account_id == "D" and d.choice.lane == "spare"


async def test_other_group_with_room_refused(redis_kc, seed):
    # 7.21 (E249) "member of another group": refused even with sharing on
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "X", "olga", "research", [CLAUDE], sharing=True)
    await seed.account(redis_kc, "A", "ben", "platform", [CLAUDE], windows=(("5h", 99.9),))
    d = await route(redis_kc, seed, "priya")
    assert d.choice is None and d.refusal.code == "keyconnect_no_room"


async def test_allow_list(redis_kc, seed):
    # 3.52 (E158): A (70% room) lacks X; B (10% room) has X -> all to B
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "A", "ben", "platform", ["anthropic/other"], limit=80, windows=(("5h", 10.0),))
    await seed.account(redis_kc, "B", "kenji", "platform", [CLAUDE], limit=80, windows=(("5h", 70.0),))
    picks = {(await route(redis_kc, seed, "priya")).choice.account.account_id for _ in range(20)}
    assert picks == {"B"}


async def test_model_not_available_when_no_allow_list_serves(redis_kc, seed):
    # 3.23 (E124): 404 not 429
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "A", "ben", "platform", ["anthropic/x"])
    await seed.account(redis_kc, "B", "kenji", "platform", ["anthropic/y"])
    d = await route(redis_kc, seed, "priya")
    assert d.refusal.status == 404 and d.refusal.code == "keyconnect_model_not_available"


async def test_no_room_retry_after_is_earliest_reset(redis_kc, seed):
    # gateway-runtime "No room": Retry-After = earliest reset
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "A", "ben", "platform", [CLAUDE], windows=(("5h", 70.0),))
    await redis_kc.hset(keys.cooldown(account_id="A"), "until_ms", seed.NOW + 1_200_000)
    d = await route(redis_kc, seed, "priya")
    assert d.refusal.status == 429 and d.refusal.retry_after_s == 1200


async def test_queue_order_and_spare_headroom(redis_kc, seed):
    # share-requests "Use number 1 first", "Skip items without the model", "Most headroom in the spare tokens"
    await seed.user(redis_kc, "ben", "platform", queue=["own:GLM", "own:CL", "spare"])
    await seed.account(redis_kc, "GLM", "ben", "platform", ["zai/glm-4.6"], family="zai", sharing=False)
    await seed.account(redis_kc, "CL", "ben", "platform", [CLAUDE], sharing=False)
    assert (await route(redis_kc, seed, "ben", model="zai/glm-4.6")).choice.account.account_id == "GLM"
    assert (await route(redis_kc, seed, "ben")).choice.account.account_id == "CL"
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "SA", "x", "platform", [CLAUDE], limit=80, windows=(("5h", 40.0),))
    await seed.account(redis_kc, "SB", "y", "platform", [CLAUDE], limit=80, windows=(("5h", 45.0),))
    await redis_kc.hset(keys.account_reservations(account_id="SA"), "r9", f"x|own|2|{seed.NOW + 600_000}")
    d = await route(redis_kc, seed, "priya")
    assert d.choice.account.account_id == "SA"  # 80-40-2 = 38 against 35


async def test_spare_order_from_the_group_rules(redis_kc, seed):
    """Change group-admins-and-admin-plugin: the default spare order takes the earliest reset; the group's mirrored
    `spareOrder` (kc:group:*:rules) changes the pick on the next routing decision."""
    import json

    await seed.user(redis_kc, "bob", "platform")
    await seed.account(redis_kc, "JOHNNY", "johnny", "platform", [CLAUDE], limit=70, windows=(("weekly", 20.0),))
    await seed.account(redis_kc, "DEREK", "derek", "platform", [CLAUDE], limit=70, windows=(("weekly", 45.0),))
    await redis_kc.hset(keys.window(account_id="JOHNNY", window="weekly"), "reset_ms", seed.NOW + 52 * 3600_000)
    await redis_kc.hset(keys.window(account_id="DEREK", window="weekly"), "reset_ms", seed.NOW + 6 * 3600_000)
    assert (await route(redis_kc, seed, "bob")).choice.account.account_id == "DEREK"  # resets in 6 h, not 2 days
    order = [{"key": "headroom", "dir": "desc"}]
    await redis_kc.set(keys.group_rules(group_id="platform"), json.dumps({"spareOrder": order}))
    assert (await route(redis_kc, seed, "bob")).choice.account.account_id == "JOHNNY"  # 50% room against 25%


async def test_conversation_key_order(redis_kc, seed):
    # 3.18 (E116): pins P->B, S->C, U->D; requests {P,S,U}, {S,U}, {U} -> B, C, D
    await seed.user(redis_kc, "priya", "platform")
    for a in "BCD":
        await seed.account(redis_kc, a, "ben", "platform", [CLAUDE])
    P = {"prompt_cache_key": "P"}
    S = {"proxy_server_request": {"headers": {"X-Session-Id": "S"}}}
    U = {"metadata": {"user_id": "U_session_1"}}
    for data, acct in ((P, "B"), (S, "C"), (U, "D")):
        await redis_kc.hset(keys.pin(key_hash="kh", conv_hash=convkey.conv_hash(data, "kh")), "account_id", acct)
    for data, want in (({**P, **S, **U}, "B"), ({**S, **U}, "C"), (U, "D")):
        d = await route(redis_kc, seed, "priya", conv=convkey.conv_hash(data, "kh"))
        assert d.choice.account.account_id == want and d.choice.sticky


def test_conversation_key_fallback_is_scoped_to_the_key():
    data = {"input": [{"role": "user", "content": "hi"}], "proxy_server_request": {"headers": {}}}
    assert convkey.conv_hash(data, "k1") == convkey.conv_hash({**data, "input": data["input"] * 2}, "k1")
    assert convkey.conv_hash(data, "k1") != convkey.conv_hash(data, "k2")


@pytest.mark.parametrize(("pinned", "sticky"), [(True, True), (False, False)])
async def test_pin_kept_or_expired(redis_kc, seed, ledger, pinned, sticky):
    # 3.19 (E118): pin TTL is 1 h; within it the turn stays (kept pin), after it the pin is absent -> fresh
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "A", "ben", "platform", [CLAUDE], windows=(("5h", 50.0),))
    await seed.account(redis_kc, "B", "kenji", "platform", [CLAUDE], windows=(("5h", 10.0),))
    if pinned:
        await ledger.pin("kh", "c1", "A", CLAUDE, seed.NOW)
        assert 3_599_000 < await redis_kc.pttl(keys.pin(key_hash="kh", conv_hash="c1")) <= 3_600_000
    d = await route(redis_kc, seed, "priya")
    assert d.choice.sticky is sticky
    assert d.choice.account.account_id == ("A" if pinned else "B")


async def test_failover_stays_in_family(redis_kc, seed, ledger):
    # 3.21 (E121): A (Claude, cooldown), B lacks the model, C serves, D is Copilot -> C
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "A", "ben", "platform", [CLAUDE])
    await seed.account(redis_kc, "B", "ben", "platform", ["anthropic/other"])
    await seed.account(redis_kc, "C", "kenji", "platform", [CLAUDE], windows=(("5h", 30.0),))
    await seed.account(redis_kc, "D", "tom", "platform", [CLAUDE], family="github_copilot", windows=(("5h", 0.0),))
    await ledger.pin("kh", "c1", "A", CLAUDE, seed.NOW)
    await ledger.cooldown("A", seed.NOW, "5xx")
    d = await route(redis_kc, seed, "priya")
    assert d.choice.account.account_id == "C" and d.drop_pin and not d.choice.sticky


async def test_no_cross_family_move(redis_kc, seed, ledger):
    # gateway-runtime "No cross-family move": only Copilot has room -> 429 with the Claude reset
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "A", "ben", "platform", [CLAUDE])
    await seed.account(redis_kc, "D", "tom", "platform", [CLAUDE], family="github_copilot", windows=(("5h", 0.0),))
    await ledger.pin("kh", "c1", "A", CLAUDE, seed.NOW)
    await redis_kc.hset(keys.cooldown(account_id="A"), "until_ms", seed.NOW + 900_000)
    d = await route(redis_kc, seed, "priya")
    assert d.refusal.code == "keyconnect_no_room" and d.refusal.retry_after_s == 900


async def test_expired_token_skipped_and_refresh_requested(redis_kc, seed):
    # gateway-runtime "Expired token on first use"
    await seed.user(redis_kc, "ben", "platform", queue=["own:A", "own:B", "spare"])
    await seed.account(redis_kc, "A", "ben", "platform", [CLAUDE], token_expires_ms=seed.NOW - 120_000)
    await seed.account(redis_kc, "B", "ben", "platform", [CLAUDE])
    d = await route(redis_kc, seed, "ben")
    assert d.choice.account.account_id == "B" and d.refresh == ["A"]


async def test_degraded_serves_own_accounts_only(redis_kc, seed):
    # gateway-runtime "Ledger Redis down" (decision half): own account only, never the shared one
    await seed.user(redis_kc, "priya", "platform")
    await seed.account(redis_kc, "OWN", "priya", "platform", [CLAUDE], windows=(("5h", 90.0),))
    await seed.account(redis_kc, "ANA", "ana", "platform", [CLAUDE], windows=(("5h", 0.0),))
    copy = state.Copy()
    await copy.refresh(redis_kc)
    snap = copy.snapshot("priya")
    deps = {"dep-OWN", "dep-ANA"}
    d = routing.decide(snap, CLAUDE, deps, seed.NOW, degraded=True)
    assert d.choice.account.account_id == "OWN" and d.choice.lane == "own"
    await redis_kc.hset(keys.cooldown(account_id="OWN"), "until_ms", seed.NOW + 5_000)
    await copy.refresh(redis_kc)
    d = routing.decide(copy.snapshot("priya"), CLAUDE, deps, seed.NOW, degraded=True)
    assert d.refusal.code == "keyconnect_no_room" and d.refusal.retry_after_s == 5


# ------------------------------------------------------------------ 7.52 (P201): slack for the atomic reserve
def _acct(**kw):
    from keyconnect_plugin.quota import Account, Window

    base = dict(sharing=True, limit_pct=60.0, windows=(Window("5h", 50.0, 10**13 + 3 * 3600_000, 10**13, 18000),))
    base.update(kw)
    return Account("A", "ben", "platform", "subscription_window", **base)


def test_hold_slack_spare_lane():
    from keyconnect_plugin.quota import Hold

    now = 10**13
    a = _acct(holds=(Hold("maya", "spare", 1.0),))
    # limit 60: used 50 + held 1 + resv 0.5 -> 8.5 more may land before the reserve; the caller's allowance
    # (60-50)/1 x taper 0.5 = 5 is not touched by other people's holds
    assert routing.hold_slack(routing.Choice(a, "spare", 0.5), "priya", now) == pytest.approx(8.5, abs=1e-3)


def test_slot_cap_is_the_callers_share_on_spare_slots():
    # 7.55 (P206): 7 slots, owner keeps 1, 3 others active -> 2 each; re-checked atomically by the reserve
    now = 10**13
    import dataclasses

    a = _acct(parallel_limit=7, active={"u1": now, "u2": now, "u3": now})
    a = dataclasses.replace(a, plan="rate_limited")
    assert routing.slot_cap(routing.Choice(a, "spare", 1), "u1", now) == 2
    assert routing.slot_cap(routing.Choice(a, "own", 1), "ben", now) is None
    assert routing.slot_cap(routing.Choice(_acct(), "spare", 0.5), "u1", now) is None  # percent plan


def test_hold_slack_owner_and_gift_lanes():
    from keyconnect_plugin.quota import Gift

    now = 10**13
    a = _acct(gifts=(Gift("g1", "priya", 10.0, used_pct={"5h": 7.0}),))
    assert routing.hold_slack(routing.Choice(a, "own", 0.5), "ben", now) is None
    # gift lane: 3% unused - 0.5 -> 2.5 more holds on the gift may land
    assert routing.hold_slack(routing.Choice(a, "gift:g1", 0.5), "priya", now) == pytest.approx(2.5, abs=1e-3)
    # pinned: only the last room (100 - 50 - 2 x 0.5) counts
    sticky = routing.Choice(a, "spare", 0.5, sticky=True)
    assert routing.hold_slack(sticky, "priya", now) == pytest.approx(49.0, abs=1e-3)
