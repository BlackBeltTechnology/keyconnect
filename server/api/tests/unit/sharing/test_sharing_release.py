"""Unused gift released near the reset (tasks 8.17, 8.18): `keyconnect_plugin.quota.gift_release` and the
spare-token reservation `unused_gifts` that uses it."""

import pytest
from keyconnect_plugin import quota

NOW = 1_000_000_000_000
H = 3_600_000


def _account(unused: float, pace_h: float, left_ms: int, length_s: int) -> quota.Account:
    w = quota.Window("w", used_pct=20.0, reset_ms=NOW + left_ms, observed_ms=NOW, length_s=length_s)
    g = quota.Gift("g1", receiver="tomas", amount=unused, pace={"w": pace_h})
    return quota.Account("a1", owner="ana", group_id="g", plan="subscription_window", windows=[w], gifts=[g])


@pytest.mark.parametrize(
    ("unused", "pace_h", "left_ms", "length_s", "released"),
    [
        # 8.17 E287: weekly window, unused 10%, pace 7.2%/day; 16.9 h left -> 0; 16.7 h left -> needs 5.01%
        (10.0, 7.2 / 24, int(16.9 * H), 7 * 86400, 0.0),
        (10.0, 7.2 / 24, int(16.7 * H), 7 * 86400, 4.99),
        # 8.18 E288: 5-hour window, unused 8%, pace 6%/h; 31 min left -> 0; 29 min left -> needs 2.9%
        (8.0, 6.0, 31 * 60_000, 5 * 3600, 0.0),
        (8.0, 6.0, 29 * 60_000, 5 * 3600, 5.1),
    ],
)
def test_unused_gift_released_near_the_reset(unused, pace_h, left_ms, length_s, released):
    assert quota.gift_release(unused, pace_h, left_ms / H, length_s) == pytest.approx(released, abs=1e-9)
    a = _account(unused, pace_h, left_ms, length_s)
    assert quota.unused_gifts(a, NOW, "w") == pytest.approx(unused - released, abs=1e-9)


def test_no_pace_estimate_releases_nothing():
    assert quota.gift_release(10.0, None, 1.0, 7 * 86400) == 0.0
    assert quota.pace([[0.3, 0.2]]) is None  # fewer than 2 completed windows
