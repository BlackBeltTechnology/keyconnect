"""L1: the group's spare order ranks accounts inside the spare tokens (change group-admins-and-admin-plugin,
share-requests "Spare order sort keys", "The queue picks the first item that serves the model")."""

import dataclasses

from keyconnect_plugin import routing
from keyconnect_plugin.quota import Account, Window

NOW = 10**13
H = 3600_000
DEFAULT = routing.DEFAULT_SPARE_ORDER


def _w(name, used, reset_h, rate=None):
    return Window(name, used, NOW + int(reset_h * H), NOW, 18000 if name == "5h" else 604800, rate=rate)


def _acct(aid, owner="ben", plan="subscription_window", windows=(), **kw):
    base = dict(sharing=True, limit_pct=70.0, family="anthropic", windows=tuple(windows))
    base.update(kw)
    return Account(aid, owner, "platform", plan, **base)


def _rank(accounts, order=DEFAULT):
    return [a.account_id for a in sorted(accounts, key=lambda a: routing.spare_rank(a, order, NOW))]


JOHNNY = _acct("johnny", "johnny", windows=(_w("5h", 8, 3), _w("weekly", 20, 52)))  # binds weekly: 50% in 2d 4h
DEREK = _acct("derek", "derek", windows=(_w("5h", 0, 4), _w("weekly", 45, 6)))  # binds weekly: 25% in 6h
COPILOT = _acct("copilot", "johnny", plan="rate_limited", limit_pct=None, parallel_limit=10, family="github")


def test_default_order_takes_the_earliest_reset_first():
    """Scenario: Earliest reset first in the spare tokens (Derek resets in 6 h, Johnny in 2 days)."""
    assert _rank([JOHNNY, DEREK]) == ["derek", "johnny"]


def test_binding_window_decides_the_reset():
    """Scenario: Binding window decides the reset: 5-hour has 30% room (2 h), weekly 10% (4 days) -> 4 days."""
    a = _acct("a", windows=(_w("5h", 40, 2), _w("weekly", 60, 96)))
    assert routing.binding_reset_ms(a, NOW) == NOW + 96 * H


def test_most_headroom_breaks_a_reset_tie():
    """Scenario: Most headroom in the spare tokens: same reset minute -> 38% before 35%."""
    a = _acct("a", windows=(_w("weekly", 32, 10),))
    b = _acct("b", windows=(_w("weekly", 35, 10),))
    assert _rank([b, a]) == ["a", "b"]


def test_plan_without_a_reset_ranks_after_a_window_plan():
    """Scenario: Plan without a reset: rate-limited / dollar plans count as resetting never."""
    assert _rank([COPILOT, JOHNNY]) == ["johnny", "copilot"]
    assert routing.binding_reset_ms(COPILOT, NOW) == float("inf")


def test_group_order_puts_plan_type_first():
    """Scenario: Group order puts plan type first."""
    order = ({"key": "planType", "rank": ["rate_limited", "subscription_window"]}, {"key": "reset", "dir": "asc"})
    assert _rank([DEREK, COPILOT, JOHNNY], order) == ["copilot", "derek", "johnny"]


def test_unlisted_provider_goes_last():
    """Scenario: Unlisted provider."""
    gemini = dataclasses.replace(DEREK, account_id="gemini", family="google")
    glm = dataclasses.replace(JOHNNY, account_id="glm", family="zai")
    order = ({"key": "provider", "rank": ["zai", "anthropic"]},)
    assert _rank([gemini, DEREK, glm], order) == ["glm", "derek", "gemini"]


def test_capacity_unknown_last_both_ways():
    big = _acct("big", windows=(_w("5h", 0, 1, rate=400000),))
    small = _acct("small", windows=(_w("5h", 0, 1, rate=10000),))
    unknown = _acct("unknown", windows=(_w("5h", 0, 1),))
    assert _rank([unknown, small, big], ({"key": "capacity", "dir": "desc"},)) == ["big", "small", "unknown"]
    assert _rank([unknown, big, small], ({"key": "capacity", "dir": "asc"},)) == ["small", "big", "unknown"]


def test_owner_rank_and_final_tiebreak_pins_then_id():
    order = ({"key": "owner", "rank": ["derek"]},)
    assert _rank([JOHNNY, DEREK], order) == ["derek", "johnny"]
    p1 = dataclasses.replace(JOHNNY, account_id="b", pins=1)
    p0 = dataclasses.replace(JOHNNY, account_id="c", pins=0)
    same = dataclasses.replace(JOHNNY, account_id="a", pins=1)
    assert _rank([p1, same, p0]) == ["c", "a", "b"]


def test_latest_reset_first_when_asked():
    assert _rank([DEREK, JOHNNY], ({"key": "reset", "dir": "desc"},)) == ["johnny", "derek"]


def test_unparseable_order_falls_back_to_the_default():
    assert routing.spare_order_of('{"spareOrder": [{"key": "reset", "dir": "desc"}]}') == (
        {"key": "reset", "dir": "desc"},
    )
    assert routing.spare_order_of(None) == DEFAULT
    assert routing.spare_order_of("{not json") == DEFAULT
    assert routing.spare_order_of('{"highestLimit": 70}') == DEFAULT


def test_ranking_cost_fits_the_cpu_budget():
    """gateway-runtime "Routing latency budget": the plugin may cost at most 3 ms of CPU per request. Ranking a
    50-account group with a 4-key order must take a small fraction of that (the view stays one round trip)."""
    import time

    accounts = [
        _acct(f"a{i}", windows=(_w("5h", i % 60, 1 + i % 5, rate=1000 * i), _w("weekly", i % 40, 10 + i)))
        for i in range(50)
    ]
    order = (
        {"key": "planType", "rank": ["unlimited", "subscription_window"]},
        {"key": "reset", "dir": "asc"},
        {"key": "headroom", "dir": "desc"},
        {"key": "capacity", "dir": "desc"},
    )
    runs = 200
    t = time.process_time()
    for _ in range(runs):
        sorted(accounts, key=lambda a: routing.spare_rank(a, order, NOW))
    per_decision_ms = (time.process_time() - t) / runs * 1000
    assert per_decision_ms < 1.0, per_decision_ms
