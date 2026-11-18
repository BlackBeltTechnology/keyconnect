"""Refresh timing (tasks 3.36, 6.16, 6.17, 6.18, 6.21, 6.22, 6.24, 6.28, 6.36, 6.37)."""

import random

from keyconnect_api.accounts import deployments
from keyconnect_api.accounts import schedule as s

H, D = 3600, 86400
T0 = 1_700_000_000.0


def test_3_36_claude_8h_refresh_at_6h24_and_payload_only_api_key():
    assert s.access_due(T0, T0 + 8 * H) == T0 + 6 * H + 24 * 60
    body = deployments.token_body("dep-1", "sk-ant-oat-new", 123)
    assert body["litellm_params"] == {"api_key": "sk-ant-oat-new"}
    assert body["model_info"] == {"id": "dep-1", "kc_token_expires": 123}


def test_6_16_refresh_timing_in_use():
    kw = {"issued_at": T0, "expires_at": T0 + 8 * H, "used_since_refresh": True, "keepalive_at": None}
    assert not s.is_due(T0 + 6 * H + 23 * 60 + 59, **kw)
    assert s.is_due(T0 + 6 * H + 24 * 60, **kw)


def test_6_17_idle_no_access_refresh_until_used():
    kw = {"issued_at": T0, "expires_at": T0 + 8 * H, "keepalive_at": T0 + 20 * D}
    assert not s.is_due(T0 + 6 * H + 24 * 60, used_since_refresh=False, **kw)
    assert s.is_due(T0 + 7 * H + 12 * 60, used_since_refresh=True, **kw)


def test_minimum_interval_never_delays_needed_refresh():
    """Min interval 1 h, lifetime 30 min, in use -> refreshed 24 min after issue."""
    assert s.keepalive_interval(3600, None) == 3600
    assert s.is_due(T0 + 24 * 60, issued_at=T0, expires_at=T0 + 1800, used_since_refresh=True, keepalive_at=T0 + 3600)


def _simulate(interval: float, days: int, rng: random.Random) -> list[float]:
    t, gaps = 0.0, []
    while t < days * D:
        g = s.jittered(interval, rng)
        gaps.append(g)
        t += g
    return gaps


def test_6_18_keepalive_interval_and_90_idle_days():
    a = s.keepalive_interval(40 * D, 30 * D)
    b = s.keepalive_interval(1 * D, 30 * D)
    assert a == 24 * D and b == 1 * D
    for interval in (a, b):
        gaps = _simulate(interval, 90, random.Random(1))
        assert max(gaps) < 30 * D


def test_6_36_jitter_only_earlier_over_1000_cycles():
    rng = random.Random(7)
    gaps = [s.jittered(24 * D, rng) for _ in range(1000)]
    assert all(21.6 * D <= g <= 24.0 * D for g in gaps)


def test_6_21_backoff_schedule_capped_at_900():
    t, times = 0.0, []
    for n in range(1, 8):
        t += s.backoff_s(n)
        times.append(t)
    assert times == [30, 90, 210, 450, 930, 1830, 2730]  # 10:00:30, 10:01:30 ... 10:45:30


def test_6_21_outage_never_needs_login_and_failing_after_15_min():
    """503 forever from 10:00:00, token valid till 12:00: failing from 10:15:30, never "needs login"."""
    first, exp = 0.0, 2 * H
    assert not s.refresh_failing(450, 5, first, exp)  # after 10:07:30
    assert s.refresh_failing(930, 6, first, exp)  # 10:15:30


def test_short_blip_never_failing():
    assert not s.refresh_failing(90, 3, 0, H)


def test_6_22_token_expiry_while_failing():
    first, exp = 0.0, 60.0  # failures at 10:00:00 and 10:00:30, token expires 10:01:00
    assert not s.refresh_failing(59, 2, first, exp)
    assert s.refresh_failing(60, 2, first, exp)
    assert not s.refresh_failing(90, 0, None, exp + 8 * H)  # 10:01:30 success resets


def test_6_24_expiring_soon_48h():
    assert s.expiring_soon(T0, T0 + 47 * H + 59 * 60, None)
    assert not s.expiring_soon(T0, T0 + 48 * H + 60, None)


def test_6_37_expiring_soon_once_per_expiry():
    exp, sent, notified = T0 + 47 * H, 0, None
    for i in range(30):
        if s.expiring_soon(T0 + i * H, exp, notified):
            sent, notified = sent + 1, exp
    assert sent == 1
    exp2 = T0 + 30 * D
    assert not s.expiring_soon(T0 + 2 * D, exp2, notified)
    assert s.expiring_soon(exp2 - 40 * H, exp2, notified)


def test_6_28_disabled_owner_keepalive_30_days():
    dis = T0
    assert s.keepalive_allowed(dis + 29 * D, dis)
    assert not s.keepalive_allowed(dis + 30 * D, dis)
    assert not s.keepalive_allowed(dis + 32 * D, dis)
