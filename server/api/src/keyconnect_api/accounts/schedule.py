"""Refresh timing rules (pure; times are epoch seconds). subscription-accounts: access token refresh
timing, idle keep-alive, refresh errors and the "refresh failing" state, the expiry notification ladder,
accounts of a disabled owner; gap answers G27, G28, G31."""

import random

ACCESS_SHARE = 0.8  # refresh an access token in use at 80% of its lifetime
BACKOFF_FIRST_S = 30
BACKOFF_CAP_S = 900
FAILING_AFTER_FAILURES = 3
FAILING_AFTER_S = 15 * 60
EXPIRING_SOON_S = 48 * 3600
DISABLED_KEEPALIVE_S = 30 * 86400
JITTER = 0.10


def access_due(issued_at: float, expires_at: float) -> float:
    return issued_at + ACCESS_SHARE * (expires_at - issued_at)


def keepalive_interval(min_interval_s: int | None, refresh_lifetime_s: int | None) -> float | None:
    """Smaller of the provider minimum and 80% of the refresh token's lifetime; None = no keep-alive."""
    options = [float(v) for v in (min_interval_s, refresh_lifetime_s and ACCESS_SHARE * refresh_lifetime_s) if v]
    return min(options) if options else None


def jittered(interval_s: float, rng: random.Random | None = None) -> float:
    """Uniformly 0..10% earlier than the interval, never later (G27)."""
    return interval_s * (1 - (rng or random).uniform(0, JITTER))


def is_due(
    now: float,
    *,
    issued_at: float | None,
    expires_at: float | None,
    used_since_refresh: bool,
    keepalive_at: float | None,
) -> bool:
    """An access token in use refreshes at 80% (a provider minimum never delays it); an idle account only
    at its keep-alive time. An expired token in use is due at once (first use after expiry)."""
    if (
        used_since_refresh
        and issued_at is not None
        and expires_at is not None
        and now >= access_due(issued_at, expires_at)
    ):
        return True
    return keepalive_at is not None and now >= keepalive_at


def backoff_s(failures: int) -> float:
    """Delay after the n-th failure in a row: 30 s doubling, capped at 15 min."""
    return float(min(BACKOFF_FIRST_S * 2 ** max(failures - 1, 0), BACKOFF_CAP_S))


def refresh_failing(now: float, failures: int, first_failure_at: float | None, access_expires_at: float | None) -> bool:
    """3+ failures in a row and 15 min since the first, or the access token expired while refresh fails."""
    if failures <= 0 or first_failure_at is None:
        return False
    if failures >= FAILING_AFTER_FAILURES and now - first_failure_at >= FAILING_AFTER_S:
        return True
    return access_expires_at is not None and now >= access_expires_at


def expiring_soon(now: float, refresh_expires_at: float | None, notified_for: float | None) -> bool:
    """Once per known refresh-token expiry inside 48 h; a new expiry value re-arms it (G28)."""
    if refresh_expires_at is None or refresh_expires_at - now >= EXPIRING_SOON_S:
        return False
    return notified_for != refresh_expires_at


def keepalive_allowed(now: float, owner_disabled_at: float | None) -> bool:
    """Keep-alive continues for 30 days after the owner is disabled, then stops."""
    return owner_disabled_at is None or now - owner_disabled_at < DISABLED_KEEPALIVE_S
