"""L1: providers shared with all groups (change group-admins-and-admin-plugin D18, subscription-accounts "Shared
providers are last in the order and capped per group"). A shared account has no owner and no group; keyconnect-api
lists it in each group's account set with that group's cap (`kc:acct:<id>:caps`). Routing tries it only after the
caller's own accounts, gifts and the group's spare tokens, on lane `shared:<group>`, while the group's 7-day spend on
it plus its in-flight holds stay under the cap; a group at its cap gets the typed 429 with the time its oldest spend
leaves the week."""

import math

from keyconnect_plugin import quota as q
from keyconnect_plugin import routing, state
from keyconnect_plugin.events import Source
from keyconnect_plugin.ledger import keys

CLAUDE = "anthropic/claude-sonnet-4-5"
DAY = 86_400_000
GROUPS = ("platform", "data", "research", "design")


async def shared(r, seed, account_id="SH", caps=None, budget=200, models=(CLAUDE,), **fields):
    """The mirror of a shared provider the way keyconnect-api writes it: listed in every group with a cap."""
    caps = caps if caps is not None else {g: 25 for g in GROUPS}
    dep = f"dep-{account_id}"
    h = {
        "owner": "",
        "group": "",
        "shared_all": "1",
        "provider": "anthropic",
        "family": "anthropic",
        "plan": "metered",
        "status": "active",
        "deployment_id": dep,
        "sharing": "0",
        "limit_pct": "",
        "weekly_budget_usd": str(budget),
        **fields,
    }
    await r.hset(keys.account(account_id=account_id), mapping=h)
    await r.sadd(keys.account_models(account_id=account_id), *models)
    await r.set(keys.deployment_account(deployment_id=dep), account_id)
    if caps:
        await r.hset(keys.shared_caps(account_id=account_id), mapping={g: str(v) for g, v in caps.items()})
    for g in caps:
        await r.sadd(keys.group_accounts(group_id=g), account_id)
    return dep


async def spent(r, account_id, group, usd, ts):
    await r.zadd(keys.shared_spend(account_id=account_id, group_id=group), {f"r-{group}-{ts}|{usd}": ts})
    await r.zadd(keys.spend(account_id=account_id), {f"r-{group}-{ts}|{usd}": ts})


async def snapshot(r, seed, user, now=None, model=CLAUDE):
    now = now or seed.NOW
    caller = await state.load_caller(r, user)
    deployments = {d.removeprefix(keys.PREFIX + "deploy:") for d in await r.keys("kc:deploy:*")}
    return await state.load(r, caller, model, deployments, "kh", "c1", now), deployments


async def route(r, seed, user, now=None):
    now = now or seed.NOW
    snap, deps = await snapshot(r, seed, user, now)
    return routing.decide(snap, CLAUDE, deps, now)


async def test_view_carries_the_callers_group_cap_and_spend(redis_kc, seed):
    await seed.user(redis_kc, "dan", "data")
    await shared(redis_kc, seed)
    await spent(redis_kc, "SH", "data", 30.0, seed.NOW - 2 * DAY)
    await spent(redis_kc, "SH", "platform", 70.0, seed.NOW - DAY)
    snap, _ = await snapshot(redis_kc, seed, "dan")
    a = snap.accounts["SH"]
    assert a.shared_all and a.group_cap_pct == 25.0
    assert math.isclose(a.group_spend_7d, 30.0) and math.isclose(a.spend_7d, 100.0)
    assert a.group_spend_oldest_ms == seed.NOW - 2 * DAY


async def test_own_accounts_first(redis_kc, seed):
    """Scenario "Own accounts first": Bob's own Claude Pro with room serves; the shared key is not used."""
    await seed.user(redis_kc, "bob", "platform")
    await seed.account(redis_kc, "BOB", "bob", "platform", [CLAUDE], windows=(("5h", 20.0),))
    await shared(redis_kc, seed)
    d = await route(redis_kc, seed, "bob")
    assert d.choice.account.account_id == "BOB" and d.choice.lane == "own"


async def test_spare_tokens_before_the_shared_key(redis_kc, seed):
    await seed.user(redis_kc, "bob", "platform")
    await seed.account(redis_kc, "ANA", "ana", "platform", [CLAUDE], windows=(("5h", 10.0),))
    await shared(redis_kc, seed)
    d = await route(redis_kc, seed, "bob")
    assert d.choice.account.account_id == "ANA" and d.choice.lane == "spare"


async def test_shared_key_after_own_and_spare(redis_kc, seed):
    await seed.user(redis_kc, "bob", "platform")
    await seed.account(redis_kc, "BOB", "bob", "platform", [CLAUDE], status="needs_login")
    await seed.account(redis_kc, "ANA", "ana", "platform", [CLAUDE], windows=(("5h", 60.0),))  # at its limit
    await shared(redis_kc, seed)
    d = await route(redis_kc, seed, "bob")
    assert d.choice.account.account_id == "SH" and d.choice.lane == "shared:platform"
    assert d.choice.source == Source.SHARED and d.choice.gift_id is None


async def test_shared_last_even_when_the_spare_tokens_are_moved_first(redis_kc, seed):
    """spareMovable lets members put the spare tokens before their own accounts, never the shared key."""
    await seed.user(redis_kc, "bob", "platform", queue=["spare", "own:BOB"])
    await seed.account(redis_kc, "BOB", "bob", "platform", [CLAUDE], windows=(("5h", 20.0),))
    await shared(redis_kc, seed)
    d = await route(redis_kc, seed, "bob")
    assert d.choice.account.account_id == "BOB"


async def test_one_group_cannot_use_it_all(redis_kc, seed):
    """Scenario "One group cannot use it all": $200 a week, 4 groups, "data" spent $50 this week: refused with the
    retry time; the other groups are still served."""
    await seed.user(redis_kc, "dan", "data")
    await seed.user(redis_kc, "bob", "platform")
    await shared(redis_kc, seed)
    oldest = seed.NOW - 3 * DAY
    await spent(redis_kc, "SH", "data", 20.0, oldest)
    await spent(redis_kc, "SH", "data", 30.0, seed.NOW - DAY)
    d = await route(redis_kc, seed, "dan")
    assert d.choice is None and d.refusal.status == 429 and d.refusal.code == "keyconnect_no_room"
    assert d.refusal.retry_after_s == (oldest + q.WEEK_MS - seed.NOW) // 1000
    d = await route(redis_kc, seed, "bob")
    assert d.choice.account.account_id == "SH" and d.choice.lane == "shared:platform"


async def test_in_flight_holds_of_the_group_count_against_its_cap(redis_kc, seed, ledger):
    await seed.user(redis_kc, "dan", "data")
    await seed.user(redis_kc, "eve", "data")
    await shared(redis_kc, seed)
    await spent(redis_kc, "SH", "data", 49.5, seed.NOW - DAY)
    await ledger.reserve("r-eve", "SH", "eve", "shared:data", 0.4, "usd", seed.NOW)
    snap, _ = await snapshot(redis_kc, seed, "dan")
    a = snap.accounts["SH"]
    assert q.shared_may(a, "data", 0.05, seed.NOW)
    assert not q.shared_may(a, "data", 0.2, seed.NOW)


async def test_group_not_listed_is_not_served(redis_kc, seed):
    """Explicit per-group list (never a wildcard): a group the mirror did not list cannot reach it."""
    await seed.user(redis_kc, "zoe", "newgroup")
    await shared(redis_kc, seed)
    d = await route(redis_kc, seed, "zoe")
    assert d.choice is None and d.refusal.status == 404


async def test_zero_cap_is_not_served(redis_kc, seed):
    await seed.user(redis_kc, "dan", "data")
    await shared(redis_kc, seed, caps={"data": 0, "platform": 100})
    d = await route(redis_kc, seed, "dan")
    assert d.choice is None and d.refusal.status == 404


async def test_settle_on_the_shared_lane_records_the_group_spend(redis_kc, seed, ledger):
    await seed.user(redis_kc, "dan", "data")
    await shared(redis_kc, seed)
    await ledger.reserve("r1", "SH", "dan", "shared:data", 1.0, "usd", seed.NOW)
    await ledger.settle("r1", "SH", "dan", CLAUDE, None, seed.NOW, 0.0, 2.5, 100.0, 2.5, shared_group="data")
    snap, _ = await snapshot(redis_kc, seed, "dan", now=seed.NOW + 1)
    assert math.isclose(snap.accounts["SH"].group_spend_7d, 2.5) and not snap.accounts["SH"].holds
    assert await ledger.actual_cost("r1", "SH", None, 2.0, shared_group="data")
    snap, _ = await snapshot(redis_kc, seed, "dan", now=seed.NOW + 1)
    assert math.isclose(snap.accounts["SH"].group_spend_7d, 2.0)


async def test_pinned_conversation_on_the_shared_key_stays_within_the_cap(redis_kc, seed):
    await seed.user(redis_kc, "dan", "data")
    await shared(redis_kc, seed)
    snap, deps = await snapshot(redis_kc, seed, "dan")
    snap = routing.Snapshot(**{**snap.__dict__, "pin_account": "SH"})
    d = routing.decide(snap, CLAUDE, deps, seed.NOW)
    assert d.choice.lane == "shared:data" and not d.choice.sticky
    await spent(redis_kc, "SH", "data", 50.0, seed.NOW - DAY)
    snap, deps = await snapshot(redis_kc, seed, "dan")
    snap = routing.Snapshot(**{**snap.__dict__, "pin_account": "SH"})
    d = routing.decide(snap, CLAUDE, deps, seed.NOW)
    assert d.choice is None and d.refusal.status == 429 and d.drop_pin


async def test_explain_names_the_shared_step(redis_kc, seed):
    await seed.user(redis_kc, "dan", "data")
    await shared(redis_kc, seed)
    snap, deps = await snapshot(redis_kc, seed, "dan")
    _, trace = routing.explain(snap, CLAUDE, deps, seed.NOW)
    assert trace[-1] == {"item": "shared", "account_id": "SH", "ok": True, "reason": "shared", "picked": True}
    await spent(redis_kc, "SH", "data", 50.0, seed.NOW - DAY)
    snap, deps = await snapshot(redis_kc, seed, "dan")
    _, trace = routing.explain(snap, CLAUDE, deps, seed.NOW)
    assert trace[-1] == {"item": "shared", "account_id": "SH", "ok": False, "reason": "group_cap"}


async def test_degraded_mode_never_uses_the_shared_key(redis_kc, seed):
    await seed.user(redis_kc, "dan", "data")
    await shared(redis_kc, seed)
    snap, deps = await snapshot(redis_kc, seed, "dan")
    d = routing.decide(snap, CLAUDE, deps, seed.NOW, degraded=True)
    assert d.choice is None


# ---- a sign-in shared with all groups (D30): the cap is a share of each limit window, not of a dollar budget
async def shared_login(r, seed, caps=None, windows=(("5h", 10.0), ("7d", 20.0)), observed=None, **fields):
    dep = await shared(r, seed, "SL", caps, plan="subscription_window", weekly_budget_usd="", **fields)
    for name, used in windows:
        await r.sadd(keys.account_windows(account_id="SL"), name)
        w = {"used_pct": used, "reset_ms": seed.NOW + DAY, "observed_ms": observed or seed.NOW, "length_s": 18000}
        await r.hset(keys.window(account_id="SL", window=name), mapping=w)
    return dep


async def used(r, seed, window, group, pct):
    k = keys.attribution(account_id="SL", window=window, reset_ms=str(seed.NOW + DAY))
    await r.hset(k, f"shared:{group}", str(pct))


async def test_shared_login_serves_within_the_groups_share_of_every_window(redis_kc, seed):
    """Scenario "Company Claude for everyone": 25% of each window per group; the other groups' use does not count."""
    await seed.user(redis_kc, "dan", "data")
    await seed.user(redis_kc, "bob", "platform")
    await shared_login(redis_kc, seed)
    await used(redis_kc, seed, "7d", "data", 24.8)
    d = await route(redis_kc, seed, "bob")
    assert d.choice.account.account_id == "SL" and d.choice.lane == "shared:platform" and d.choice.unit == "pct"
    d = await route(redis_kc, seed, "dan")  # 24.8 + 0.5 estimated is over 25 in one window
    assert d.choice is None and d.refusal.status == 429
    assert d.refusal.retry_after_s == DAY // 1000  # its window reset


async def test_shared_login_counts_in_flight_requests_of_the_group(redis_kc, seed, ledger):
    await seed.user(redis_kc, "dan", "data")
    await shared_login(redis_kc, seed)
    await used(redis_kc, seed, "5h", "data", 24.0)
    await ledger.reserve("r-eve", "SL", "eve", "shared:data", 0.8, "pct", seed.NOW)
    snap, _ = await snapshot(redis_kc, seed, "dan")
    assert q.shared_may(snap.accounts["SL"], "data", 0.2, seed.NOW)
    assert not q.shared_may(snap.accounts["SL"], "data", 0.5, seed.NOW)


async def test_shared_login_with_unknown_or_full_usage_is_closed(redis_kc, seed):
    await seed.user(redis_kc, "dan", "data")
    await shared_login(redis_kc, seed, observed=seed.NOW - 3 * 3_600_000)
    assert (await route(redis_kc, seed, "dan")).choice is None  # stale snapshot: nobody else's usage is known
    await shared_login(redis_kc, seed, caps={"data": 100}, windows=(("5h", 99.5),))
    assert (await route(redis_kc, seed, "dan")).choice is None  # no room for twice the reservation


async def test_shared_login_before_a_pay_per_token_key(redis_kc, seed):
    """Both shared: the paid plan's tokens expire anyway, so they are used before money is spent."""
    await seed.user(redis_kc, "dan", "data")
    await shared(redis_kc, seed)
    await shared_login(redis_kc, seed)
    d = await route(redis_kc, seed, "dan")
    assert d.choice.account.account_id == "SL"
