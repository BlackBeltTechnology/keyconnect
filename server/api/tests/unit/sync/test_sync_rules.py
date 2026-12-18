"""L1: sharing rules validation (5.12, 5.83)."""

import json

import pytest
from keyconnect_api.identity import rules

LAST = {**rules.DEFAULTS, "askExpiryDays": 7, "leftoverMargin": 10, "highestLimit": 70, "defaultLimit": 50}


def _apply(**change):
    return rules.parse(json.dumps({**LAST, **change}), last_valid=LAST)


@pytest.mark.parametrize(("value", "ok"), [(0, False), (1, True), (30, True), (31, False), ("7", False)])
def test_ask_expiry_days(value, ok):
    """5.12 (E1010)."""
    result = _apply(askExpiryDays=value)
    assert (result.error is None) is ok
    assert result.rules["askExpiryDays"] == (value if ok else 7)


@pytest.mark.parametrize(("value", "ok"), [(-5, False), (0, True), (12, False), (50, True), (55, False)])
def test_leftover_margin(value, ok):
    """5.12 (E1010)."""
    result = _apply(leftoverMargin=value)
    assert (result.error is None) is ok
    assert result.rules["leftoverMargin"] == (value if ok else 10)


@pytest.mark.parametrize(
    ("value", "ok"), [(5, False), (10, True), (100, True), (105, False), (73, False), ("70", False)]
)
def test_highest_limit(value, ok):
    """5.83 (X141). defaultLimit/biggestGift lowered so only highestLimit decides."""
    result = _apply(highestLimit=value, defaultLimit=10, biggestGift=5)
    assert (result.error is None) is ok
    assert result.rules["highestLimit"] == (value if ok else 70)


@pytest.mark.parametrize(("value", "ok"), [(0, False), (5, True), (70, True), (75, False)])
def test_biggest_gift(value, ok):
    """5.83 (X141): 5 <= biggestGift <= highest (70)."""
    assert (_apply(biggestGift=value).error is None) is ok


@pytest.mark.parametrize(("value", "ok"), [(5, False), (75, False), (70, True)])
def test_provider_highest_limit(value, ok):
    """5.83 (X141): providerHighestLimit.anthropic within 10..highest (70)."""
    result = _apply(providerHighestLimit={"anthropic": value})
    assert (result.error is None) is ok
    assert result.rules["providerHighestLimit"] == ({"anthropic": value} if ok else {})


def test_default_above_highest_rejected():
    assert _apply(defaultLimit=80, highestLimit=70).rules == LAST


def test_missing_fields_take_defaults_and_unparseable_keeps_last():
    """Default applies without a value (litellm-admin)."""
    assert rules.parse(json.dumps({"highestLimit": 70}), last_valid=None).rules == {
        **rules.DEFAULTS,
        "highestLimit": 70,
    }
    bad = rules.parse("{not json", last_valid=LAST)
    assert bad.error and bad.rules == LAST
    assert rules.parse(None, last_valid=None).rules == rules.DEFAULTS


def test_first_value_malformed_uses_defaults():
    """5.13 (E1011) L1 half: a new group's first value 73 -> realm defaults + error."""
    result = rules.parse(json.dumps({"highestLimit": 73}), last_valid=None)
    assert result.error and result.rules == rules.DEFAULTS


# ---- spare order (change group-admins-and-admin-plugin, litellm-admin "Sharing rules validation") ----
ORDER = [{"key": "reset", "dir": "asc"}, {"key": "headroom", "dir": "desc"}]


def test_spare_order_defaults():
    """Default spare order: reset earliest first, then most headroom; every key allowed."""
    r = rules.parse(None, last_valid=None).rules
    assert r["spareOrder"] == ORDER
    assert r["sortKeys"] == ["reset", "headroom", "planType", "provider", "capacity", "owner"]


@pytest.mark.parametrize(
    ("order", "ok"),
    [
        ([{"key": "planType", "rank": ["unlimited", "metered"]}, {"key": "reset", "dir": "asc"}], True),
        ([{"key": "provider", "rank": []}], True),
        ([{"key": "owner", "rank": ["u-1", "u-2"]}, {"key": "capacity", "dir": "desc"}], True),
        ([], False),  # 1 to 6 entries
        ([{"key": "reset", "dir": "asc"}, {"key": "reset", "dir": "desc"}], False),  # distinct keys
        ([{"key": "latency", "dir": "asc"}], False),  # unknown key
        ([{"key": "reset", "dir": "up"}], False),  # bad direction
        ([{"key": "reset"}], False),  # direction required
        ([{"key": "reset", "dir": "asc", "rank": []}], False),  # direction keys take no rank
        ([{"key": "planType", "dir": "asc"}], False),  # rank keys take a rank list, no direction
        ([{"key": "planType", "rank": ["free"]}], False),  # unknown plan type
        ([{"key": "provider", "rank": ["glm", "glm"]}], False),  # distinct rank values
        ([{"key": "provider", "rank": [3]}], False),
        ({"key": "reset"}, False),
        ([{"key": "reset", "dir": "asc", "extra": 1}], False),
    ],
)
def test_spare_order_shape(order, ok):
    result = _apply(spareOrder=order)
    assert (result.error is None) is ok
    assert result.rules["spareOrder"] == (order if ok else rules.DEFAULTS["spareOrder"])


def test_spare_order_key_not_allowed():
    """Scenario: Spare order uses a key not allowed -> rejected, last valid order stays."""
    result = _apply(sortKeys=["reset", "headroom"], spareOrder=[{"key": "provider", "rank": ["glm"]}])
    assert result.error and "not allowed" in result.error
    assert result.rules == LAST


@pytest.mark.parametrize(
    ("keys", "ok"),
    [(["reset"], True), ([], False), (["reset", "reset"], False), (["reset", "latency"], False), ("reset", False)],
)
def test_sort_keys_shape(keys, ok):
    assert (_apply(sortKeys=keys, spareOrder=[{"key": "reset", "dir": "asc"}]).error is None) is ok


def test_plan_types_match_the_account_plans():
    from typing import get_args

    from keyconnect_api.accounts.definitions import Plan

    assert set(rules.PLAN_TYPES) == set(get_args(Plan))


def test_spare_movable_default_true():
    """litellm-admin "Spare tokens movable by default" (9.1)."""
    assert rules.parse(None, None).rules["spareMovable"] is True
    assert rules.parse(json.dumps({"highestLimit": 70}), None).rules["spareMovable"] is True


@pytest.mark.parametrize(("value", "ok"), [(True, True), (False, True), ("false", False), (0, False), (None, False)])
def test_spare_movable_is_a_bool(value, ok):
    """9.1: a non-bool `spareMovable` is refused and the last valid value stays."""
    result = _apply(spareMovable=value)
    assert (result.error is None) is ok
    assert result.rules["spareMovable"] == (value if ok else True)


def test_validate_order_alone_for_the_group_admin_route():
    """group-administration "Key not allowed": the order alone against the group's allowed keys (shared helper)."""
    assert rules.validate_order(["reset", "headroom"], [{"key": "reset", "dir": "asc"}]) is None
    assert "not allowed" in rules.validate_order(["reset", "headroom"], [{"key": "owner", "rank": ["ben"]}])
