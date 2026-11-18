"""L1: unused gift released near the reset (share-requests spec; test-plan E287/E288 maths for 8.17, 8.18)."""

import pytest
from keyconnect_plugin import quota as q
from keyconnect_plugin.quota import Account, Gift, Window

NOW = 1_700_000_000_000
H = 3_600_000
MIN = 60_000
WEEK_S = 7 * 86400
FIVE_H_S = 5 * 3600


def per_day(pct: float) -> float:
    return pct / 24  # pace is percent per hour


@pytest.mark.parametrize(("hours_left", "released"), [(16.9, 0.0), (16.7, 10.0 - 5.01)])
def test_weekly_release_in_final_tenth(hours_left, released):
    # E287: weekly window, unused 10%, pace 7.2%/day; 16.9 h left: 0; 16.7 h left: needs 5.01%, 4.99% released
    got = q.gift_release(10.0, per_day(7.2), hours_left, WEEK_S)
    assert got == pytest.approx(released)


@pytest.mark.parametrize(("min_left", "released"), [(31, 0.0), (29, 8.0 - 2.9)])
def test_five_hour_release_in_final_tenth(min_left, released):
    # E288: 5-hour window, unused 8%, receiver pace 6%/h; 31 min: 0; 29 min: needs 2.9%, 5.1% released
    assert q.gift_release(8.0, 6.0, min_left / 60, FIVE_H_S) == pytest.approx(released)


def test_no_pace_releases_nothing():
    # spec "New receiver": fewer than 2 completed windows -> no pace -> stays fully reserved
    assert q.gift_release(10.0, None, 10.0, WEEK_S) == 0.0


def test_pace_above_unused_releases_nothing():
    assert q.gift_release(2.0, 1.0, 10.0, WEEK_S) == 0.0


def _account(hours_left: float, gift_pace: float | None) -> Account:
    w = Window("7d", 40.0, NOW + int(hours_left * H), NOW, WEEK_S)
    pace = {} if gift_pace is None else {"7d": gift_pace}
    gift = Gift("g1", "tomas", 15.0, used_pct={"7d": 5.0}, pace=pace)
    return Account(
        "A", "ben", "platform", "subscription_window", sharing=True, limit_pct=60.0, windows=(w,), gifts=(gift,)
    )


@pytest.mark.parametrize(
    ("hours_left", "gift_pace", "reserved"),
    [
        (10.0, per_day(14.4), 6.0),  # "Release in the final hours": 6% stays, 4% released
        (20.0, per_day(14.4), 10.0),  # "Too early to release"
        (10.0, None, 10.0),  # "New receiver"
    ],
)
def test_unused_gift_reservation_after_release(hours_left, gift_pace, reserved):
    a = _account(hours_left, gift_pace)
    assert q.unused_gifts(a, NOW, "7d") == pytest.approx(reserved)


def test_released_part_joins_the_spare_tokens():
    early, late = _account(20.0, per_day(14.4)), _account(10.0, per_day(14.4))
    # limit 60 - used 40 - reserved gift: 10 before, 6 after the release (one person, untapered at 20 pp)
    assert q.spare_allowance(early, "priya", NOW)["7d"] == pytest.approx(10.0 * 1.0)
    assert q.spare_allowance(late, "priya", NOW)["7d"] == pytest.approx(14.0 * 1.0)
    assert q.spare_headroom(late, NOW) == pytest.approx(14.0)


def test_receiver_gift_lane_unchanged():
    # the release only frees the spare tokens; the receiver's own gift lane still sees his unused gift
    a = _account(10.0, per_day(14.4))
    assert q.gift_left(a, a.gifts[0], "7d") == pytest.approx(10.0)
    assert q.gift_may(a, a.gifts[0], "tomas", 8.0, NOW)


def test_dollar_gifts_not_released():
    w = q.unused_gifts(Account("A", "ben", "p", "metered", gifts=(Gift("g", "tomas", 5.0, spend_7d=1.0),)), NOW, None)
    assert w == pytest.approx(4.0)
