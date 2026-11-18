"""WP-accounts signal handlers (registered on `gateway.signals`): refresh asks and header window snapshots."""

import uuid
from datetime import UTC, datetime

from keyconnect_api.accounts import refresh, signals
from keyconnect_api.db.models import QuotaSnapshot
from keyconnect_api.gateway import signals as dispatcher
from keyconnect_plugin.events import Signal, SignalKind
from keyconnect_plugin.ledger import keys

from .test_accounts_quota import _claude


async def test_refresh_signal_starts_a_background_refresh(monkeypatch):
    asked: list[tuple[uuid.UUID, str]] = []
    monkeypatch.setattr(refresh, "request_refresh", lambda aid, reason: asked.append((aid, reason)))
    aid = uuid.uuid4()
    await signals.on_refresh(Signal(SignalKind.REFRESH, str(aid), 1, reason="401"))
    await signals.on_refresh(Signal(SignalKind.REFRESH, "not-a-uuid", 1, reason="401"))  # dropped, no raise
    assert asked == [(aid, "401")]


async def test_window_signal_persists_snapshot_only(deps, fake_oauth, clock, monkeypatch):
    aid = await _claude(deps, fake_oauth)
    monkeypatch.setattr(signals, "_deps", lambda: deps)
    ts = int(clock.t * 1000) - 2000
    sig = Signal(SignalKind.WINDOW, str(aid), ts, window="5h", used_pct=41.0, reset_ms=ts + 3_600_000, length_s=18_000)
    await signals.on_window(sig)
    async with deps.sessions() as s:
        row = await s.get(QuotaSnapshot, (aid, "5h"))
    assert row is not None
    assert (row.used_pct, row.source, row.observed_at) == (41.0, "header", datetime.fromtimestamp(ts / 1000, UTC))
    assert row.reset_at == datetime.fromtimestamp((ts + 3_600_000) / 1000, UTC)
    assert not await deps.redis.exists(keys.window(account_id=str(aid), window="5h"))  # the plugin wrote redis-kc


def test_register_installs_both_kinds():
    signals.register()
    try:
        assert dispatcher._handlers["refresh"] is signals.on_refresh
        assert dispatcher._handlers["window"] is signals.on_window
    finally:
        dispatcher.unregister("refresh")
        dispatcher.unregister("window")
