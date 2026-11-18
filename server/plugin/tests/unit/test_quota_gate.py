"""L1: quota gate maths (task 7.2) and account routability (3.28)."""

import dataclasses

import pytest
from keyconnect_plugin import quota as q
from keyconnect_plugin.quota import Account, Gift, Hold, Window

NOW = 1_700_000_000_000
H = 3_600_000
MIN = 60_000
S = 1000


def win(used, name="5h", length_s=5 * 3600, age_ms=0, reset_in_ms=3 * H, pace=None, rate=None):
    return Window(name, used, NOW + reset_in_ms, NOW - age_ms, length_s, rate=rate, owner_pace=pace)


def acct(**kw):
    base = dict(
        account_id="A",
        owner="ben",
        group_id="platform",
        plan="subscription_window",
        family="anthropic",
        sharing=True,
        limit_pct=60.0,
        windows=(win(30.0),),
    )
    base.update(kw)
    return Account(**base)


def active(*users, ago_ms=MIN):
    return {u: NOW - ago_ms for u in users}


# ------------------------------------------------------------------ dollar plans
def dollar(**kw):
    base = dict(plan="metered", windows=(), weekly_budget_usd=50.0)
    base.update(kw)
    return acct(**base)


def test_dollar_share_is_untapered():
    # 7.6 (E234)
    a = dollar(limit_pct=80.0, spend_7d=35.0)
    assert q.spare_may(a, "priya", 3.00, NOW)


@pytest.mark.parametrize(("spend", "served"), [(19.40, True), (19.41, False)])
def test_dollar_gate_at_the_limit(spend, served):
    # 7.9 (E237)
    assert q.spare_may(dollar(limit_pct=40.0, spend_7d=spend), "priya", 0.60, NOW) is served


def test_rolling_7_day_spend():
    # 7.10 (E238)
    monday_9 = NOW
    week = 7 * 24 * H
    assert q.rolling_spend([(4.00, monday_9)], monday_9 + week - S) == 4.00
    assert q.rolling_spend([(4.00, monday_9)], monday_9 + week + S) == 0.0


def test_dollar_gift_reservation_counts():
    # quota "Gift reservation counts": $15 spend + $5 unused gift + $0.60 > $20
    g = Gift("g1", "tomas", 10.0, spend_7d=5.0)
    a = dollar(limit_pct=40.0, spend_7d=15.0, gifts=(g,))
    assert not q.spare_may(a, "priya", 0.60, NOW)
    assert q.gift_may(a, g, "tomas", 0.60, NOW)


def test_reservation_estimates():
    # 7.23 (E251), 7.24 (E252), 3.15 (E112)
    assert q.estimate_pct([10_000] * 20 + [1_000_000], 10_000) == pytest.approx(1.0)
    assert q.estimate_usd([0.10, 0.20, 0.90], 50.0) == pytest.approx(0.20)
    assert q.estimate_pct([80_000], 40_000) == pytest.approx(2.0)
    assert q.estimate_usd([], 100.0) == pytest.approx(0.50)
    assert q.estimate_pct([30_000], None) == q.DEFAULT_RESERVATION_PCT


# ------------------------------------------------------------------ windows
def test_window_plan_gated_per_window():
    # 7.7 (E235)
    a = acct(windows=(win(61.0), win(20.0, "7d", 7 * 86400)))
    assert not q.spare_may(a, "priya", 0.5, NOW)
    assert 100 - max(w.used_pct for w in a.windows) == 39


def test_request_plan_multipliers():
    # 7.8 (E236)
    got = [round(q.request_plan_pct(m, 300), 3) for m in (0, 0.33, 1, 3)]
    assert got == [0.0, 0.11, 0.333, 1.0]


@pytest.mark.parametrize(
    ("length_s", "age_ms", "unknown"),
    [(5 * 3600, 2 * H - S, False), (5 * 3600, 2 * H + S, True), (45 * 60, 89 * MIN, False), (45 * 60, 91 * MIN, True)],
)
def test_stale_usage_closes_to_others(length_s, age_ms, unknown):
    # 7.14 (E242)
    a = acct(windows=(win(30.0, length_s=length_s, age_ms=age_ms),))
    assert q.usage_unknown(a, NOW) is unknown
    assert q.spare_may(a, "priya", 0.5, NOW) is not unknown
    assert q.owner_may(a, "ben", NOW)


def test_stale_usage_closes_to_gift_receivers():
    # 7.15 (E243)
    g = Gift("g1", "tomas", 10.0)
    a = acct(windows=(win(30.0, age_ms=2 * H + 10 * MIN),), gifts=(g,))
    assert not q.gift_may(a, g, "tomas", 0.5, NOW)
    assert q.owner_may(a, "ben", NOW)


def test_no_snapshot_is_unknown():
    assert q.usage_unknown(acct(windows=()), NOW)


def test_attribution():
    # 7.16 (E244)
    assert q.attribute_pct(0, 20_000) == 0.0
    assert q.attribute_pct(3_000, 20_000) == pytest.approx(0.15)
    assert q.attribute_pct(3_000, None) == 0.5


# ------------------------------------------------------------------ owner and last room
@pytest.mark.parametrize(("used", "served"), [(99.00, True), (99.01, False)])
def test_last_room_with_leftovers(used, served):
    # 7.18 (E246): leftover level 99.9% (pace 1%/h, 6 min left)
    a = acct(leftovers=True, windows=(win(used, pace=1.0, reset_in_ms=6 * MIN),))
    assert q.spare_may(a, "priya", 0.5, NOW) is served


def test_owner_never_refused():
    # 7.19 (E247)
    a = acct(windows=(win(99.8),), holds=(Hold("ben", "own", 0.5),))
    assert q.owner_may(a, "ben", NOW)


def test_gift_needs_last_room():
    # 7.20 (E248)
    g = Gift("g1", "tomas", 10.0)
    assert not q.gift_may(acct(windows=(win(99.2),), gifts=(g,)), g, "tomas", 0.5, NOW)


@pytest.mark.parametrize("sharing", [True, False])
def test_who_may_serve(sharing):
    # 7.21 (E249) gate half (other group is excluded by the routing layer)
    g = Gift("g1", "tomas", 10.0)
    a = acct(sharing=sharing, gifts=(g,))
    assert q.owner_may(a, "ben", NOW)
    assert q.gift_may(a, g, "tomas", 0.5, NOW)
    assert q.spare_may(a, "priya", 0.5, NOW) is sharing


@pytest.mark.parametrize(("owner_inflight", "served"), [(19.4, True), (19.5, True), (19.6, False)])
def test_limit_gate_counts_all_holds(owner_inflight, served):
    # 7.22 (E250)
    a = acct(windows=(win(40.0),), holds=(Hold("ben", "own", owner_inflight),))
    assert q.spare_may(a, "priya", 0.5, NOW) is served


def test_reservations_expire_from_the_gate():
    # 7.25 (E253): the reaper/TTL removes holds; a view without the hold no longer counts it
    a = acct(windows=(win(40.0),), holds=(Hold("kenji", "spare", 19.6),))
    assert not q.spare_may(a, "priya", 0.5, NOW)
    assert q.spare_may(dataclasses.replace(a, holds=()), "priya", 0.5, NOW)


@pytest.mark.parametrize(("used", "share"), [(39, 21), (40, 20), (41, 18.05), (59, 0.05), (60, 0), (61, 0)])
def test_taper(used, share):
    # 7.27 (E255)
    a = acct(windows=(win(float(used)),))
    assert q.spare_allowance(a, "priya", NOW)["5h"] == pytest.approx(share)


def test_gift_lane_not_tapered():
    # 7.28 (E256)
    g = Gift("g1", "tomas", 10.0)
    a = acct(windows=(win(58.0),), gifts=(g,), active=active("priya"))
    assert q.gift_may(a, g, "tomas", 0.5, NOW)
    assert not q.spare_may(a, "priya", 0.5, NOW)


def test_pace():
    # 7.29 (E257), 7.30 (E258), 7.48 (E2007)
    windows = [[50.0] * 5] + [[4.0] * 5] * 4
    assert q.pace(windows, 0.5) == pytest.approx(6.0)
    two = [[8.0] * 5, [8.0] * 5]
    assert q.pace(two, 0) == 8.0 and q.pace(two, 1.0) == 16.0
    assert q.pace([[8.0] * 5], 0.5) is None
    assert q.pace([[float(i) for i in range(1, 11)], []], 0.5) == pytest.approx(13.5)  # partial bucket left out


@pytest.mark.parametrize(("pace", "hours", "used", "left"), [(30, 4, 10, 0), (15, 1, 85, 0), (15, 1, 84.5, 0.5)])
def test_leftovers(pace, hours, used, left):
    # 7.31 (E259)
    assert q.leftovers(q.leftover_level(pace, hours), used) == pytest.approx(left)


def test_every_window_must_allow():
    # 7.32 (E260)
    a = acct(leftovers=True, windows=(win(40.0, pace=10.0, reset_in_ms=5 * H), win(65.0, "7d", 7 * 86400)))
    assert not q.spare_may(a, "priya", 0.5, NOW)


@pytest.mark.parametrize(("ago_ms", "each"), [(14 * MIN + 59 * S, 5.0), (15 * MIN + S, 20 / 3)])
def test_fair_split_active_window(ago_ms, each):
    # 7.33 (E261): headroom 20% (limit 60, usage 40)
    act = {**active("priya", "kenji", "tomas"), "ana": NOW - ago_ms}
    a = acct(windows=(win(30.0),), limit_pct=60.0, gifts=(Gift("g", "zoe", 10.0),), active=act)
    assert q.spare_allowance(a, "priya", NOW)["5h"] == pytest.approx(each)


def test_gift_users_do_not_count_in_the_split():
    # 7.34 (E262): Tomás used only his gift -> not in the spare active set
    a = acct(windows=(win(40.0),), active=active("priya", "kenji"))
    assert q.spare_allowance(a, "priya", NOW)["5h"] == pytest.approx(10.0)


@pytest.mark.parametrize(("inflight", "served"), [(4.5, True), (4.51, False)])
def test_request_fits_allowance(inflight, served):
    # 7.35 (E263): allowance 5%
    a = acct(
        limit_pct=80.0,
        windows=(win(55.0),),
        holds=(Hold("priya", "spare", inflight),),
        active=active("priya", "kenji", "tomas", "ana", "zoe"),
    )
    # headroom 25 split by 5 = 5, taper (80-55)/20 -> 1
    assert q.spare_may(a, "priya", 0.5, NOW) is served


@pytest.mark.parametrize(("used", "stays"), [(98.9, True), (99.0, True), (99.1, False)])
def test_pinned_turn_needs_only_room(used, stays):
    # 7.42 (E270)
    assert q.pinned_may(acct(windows=(win(used),)), "priya", 0.5, NOW) is stays


def test_pinned_turn_moves_only_for_hard_reasons():
    # 7.43 (E271)
    base = acct(windows=(win(30.0),))
    cases = [
        (dataclasses.replace(base, cooldown_until_ms=NOW + MIN), False),
        (dataclasses.replace(base, windows=(win(30.0, age_ms=3 * H),)), False),
        (dataclasses.replace(base, sharing=False), False),
        (dataclasses.replace(base, status="needs_login"), False),
        (dataclasses.replace(base, windows=(win(60.0),)), True),  # taper multiplier 0
        (dataclasses.replace(base, holds=(Hold("priya", "spare", 40.0),)), True),  # allowance exceeded
    ]
    assert [q.pinned_may(a, "priya", 0.5, NOW) for a, _ in cases] == [want for _, want in cases]


@pytest.mark.parametrize(("others", "owner_inflight", "slots"), [(4, 0, 1), (3, 3, 1), (3, 1, 2)])
def test_concurrency_slots(others, owner_inflight, slots):
    # 7.46 (E2005)
    assert q.concurrency_slots(7, others, owner_inflight) == slots


def test_concurrency_gate():
    a = acct(plan="rate_limited", windows=(), parallel_limit=7, active=active("p1", "p2"), inflight={"priya": 1})
    assert q.spare_may(a, "priya", 1, NOW)  # 6 slots / 3 people = 2 each
    assert not q.spare_may(dataclasses.replace(a, inflight={"priya": 2}), "priya", 1, NOW)
    assert not q.usage_unknown(a, NOW)  # E232: never window-gated


@pytest.mark.parametrize("priya_active", [False, True])
def test_caller_counts_in_the_split(priya_active):
    # 7.49 (E2008)
    act = active("kenji", "tomas", "ana", *(["priya"] if priya_active else []))
    a = acct(windows=(win(30.0),), active=act)
    assert q.spare_allowance(a, "priya", NOW)["5h"] == pytest.approx(7.5)


@pytest.mark.parametrize(
    ("failures", "first_ago", "routable"), [(3, 14 * MIN + 59 * S, True), (2, 20 * MIN, True), (3, 15 * MIN, False)]
)
def test_refresh_failing(failures, first_ago, routable):
    # 3.28 (E131)
    a = acct(token_expires_ms=NOW + H, refresh_failures=failures, refresh_first_fail_ms=NOW - first_ago)
    assert (q.unroutable_reason(a, NOW) is None) is routable
    if not routable:
        assert q.unroutable_reason(a, NOW) == "refresh_failing"


def test_token_expired_while_refresh_fails():
    a = acct(token_expires_ms=NOW - S, refresh_failures=1, refresh_first_fail_ms=NOW - 4 * MIN)
    assert q.unroutable_reason(a, NOW) == "refresh_failing"
    assert q.unroutable_reason(acct(token_expires_ms=NOW - S), NOW) == "token_expired"
