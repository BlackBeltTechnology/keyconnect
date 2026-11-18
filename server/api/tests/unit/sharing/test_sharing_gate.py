"""L1: the gift and spare-token rules of share-requests as the strategy applies them (WP-gateway's pure
`keyconnect_plugin.quota` / `routing`): tasks 8.13, 8.15, 8.16, 8.21, 8.30, 8.31."""

from dataclasses import replace

from keyconnect_plugin import quota as q
from keyconnect_plugin import routing

NOW = 1_800_000_000_000
H = 3_600_000
WEEK = q.WEEK_MS


def _win(used, name="7d", length_s=7 * 86400, now=NOW):
    return q.Window(name, used, now + H, now, length_s)


def _acct(aid="A", used=40.0, limit=60, gifts=(), sharing=True, plan="subscription_window", **kw):
    windows = kw.pop("windows", (_win(used),))
    return q.Account(
        aid,
        "ben",
        "g",
        plan,
        sharing=sharing,
        limit_pct=limit,
        windows=windows,
        gifts=tuple(gifts),
        deployment_id=f"d-{aid}",
        models=frozenset({"m"}),
        **kw,
    )


# 8.13: dollar gift on rolling spend
def test_dollar_gift_rolls_after_seven_days():
    t = NOW
    g = q.Gift("g1", "tomas", 10.0)
    a = _acct(plan="metered", weekly_budget_usd=100.0, limit=60, windows=())
    left = []
    for now in (t + WEEK - 1000, t + WEEK + 1000):
        spent = q.rolling_spend([(4.0, t)], now)
        left.append(q.gift_left(a, replace(g, spend_7d=spent), None))
    assert left == [6.0, 10.0]


# 8.15: gift duration ends mid-window; "until stopped" keeps serving
def test_gift_duration_ends_mid_window():
    start = NOW
    day_gift = q.Gift("g1", "tomas", 10.0, ends_ms=start + 24 * H)
    forever = q.Gift("g2", "tomas", 10.0)
    for now, expect in ((start + 24 * H - 1000, True), (start + 24 * H + 1000, False)):
        a = _acct(used=10.0, windows=(_win(10.0, now=now),), gifts=(day_gift,))
        assert q.gift_may(a, day_gift, "tomas", 0.5, now) is expect
    later = start + 3 * WEEK + 1000  # after 3 weekly resets
    a = _acct(used=10.0, windows=(_win(10.0, now=later),), gifts=(forever,))
    assert q.gift_may(a, forever, "tomas", 0.5, later)


# 8.16: an unused gift is reserved against the group's spare tokens
def test_gift_is_a_reserved_lane():
    g = q.Gift("g1", "tomas", 15.0)
    assert q.spare_may(_acct(used=40.0, gifts=(g,)), "priya", 0.5, NOW)  # lane headroom 60-40-15 = 5
    assert not q.spare_may(_acct(used=45.0, gifts=(g,)), "priya", 0.5, NOW)
    assert q.gift_may(_acct(used=45.0, gifts=(g,)), g, "tomas", 0.5, NOW)


# 8.21: spare tokens pick the most headroom, then the fewest pins
def test_spare_most_headroom_then_fewest_pins():
    def pick(a_used, a_pins, b_used, b_pins):
        accts = {"A": _acct("A", a_used, pins=a_pins), "B": _acct("B", b_used, pins=b_pins)}
        snap = routing.Snapshot("priya", "g", accts, ("spare",))
        d = routing.decide(snap, "m", {"d-A", "d-B"}, NOW)
        assert d.choice is not None
        return d.choice.account.account_id

    assert pick(30.0, 3, 30.0, 1) == "B"
    assert pick(29.9, 5, 30.0, 0) == "A"


# 8.30: one lane per reservation
def test_one_lane_per_reservation():
    def decide(left, sharing):
        g = q.Gift("g1", "tomas", 10.0, used_pct={"7d": 10.0 - left})
        a = _acct(used=10.0, gifts=(g,), sharing=sharing)
        snap = routing.Snapshot("tomas", "g", {"A": a}, ("gift:g1", "spare"))
        return routing.decide(snap, "m", {"d-A"}, NOW), a, g

    d, _, _ = decide(0.5, False)
    assert d.choice is not None and d.choice.lane == "gift:g1"
    d, _, _ = decide(0.49, False)
    assert d.choice is None and d.refusal is not None and d.refusal.status == 429
    d, a, g = decide(0.49, True)
    assert d.choice is not None and d.choice.lane == "spare"
    assert round(q.gift_left(a, g, "7d"), 2) == 0.49


# 8.31: an unused gift keeps serving past the limit until the last room
def test_gift_past_the_limit_until_last_room():
    g = q.Gift("g1", "tomas", 10.0)
    assert q.gift_may(_acct(used=75.0, gifts=(g,)), g, "tomas", 0.5, NOW)
    assert not q.gift_may(_acct(used=99.2, gifts=(g,)), g, "tomas", 0.5, NOW)
