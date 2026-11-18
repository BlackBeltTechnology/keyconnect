"""WP-accounts handlers on the signal-stream dispatcher (`gateway.signals`), registered by the accounts runner.

- `refresh` (provider 401 or expired token seen; the plugin asks at most once per account per 60 s):
  `refresh.request_refresh` (background, never blocks the dispatcher).
- `window` (header snapshot the plugin already applied in redis-kc): persisted to `quota_snapshots`.
A signal for an unknown or deleted account is logged and dropped (acked), never retried.
"""

import logging
import uuid

from keyconnect_plugin.events import Signal
from keyconnect_plugin.quota_headers import WindowReading
from sqlalchemy.exc import IntegrityError

from ..gateway import signals as dispatcher
from . import quota, refresh, service
from .service import Deps

log = logging.getLogger("keyconnect.accounts.signals")


def _deps() -> Deps:
    return service.get()


def _account(sig: Signal) -> uuid.UUID | None:
    try:
        return uuid.UUID(sig.account_id)
    except ValueError:
        log.warning("%s signal for a non-UUID account %r dropped", sig.kind, sig.account_id)
        return None


async def on_refresh(sig: Signal) -> None:
    aid = _account(sig)
    if aid is not None:
        refresh.request_refresh(aid, sig.reason or "401")


async def on_window(sig: Signal) -> None:
    aid = _account(sig)
    if aid is None or sig.window is None or sig.used_pct is None or sig.reset_ms is None:
        return
    reading = WindowReading(sig.window, sig.used_pct, sig.reset_ms, sig.length_s or 0)
    try:
        await quota.persist(_deps(), aid, [reading], "header", sig.ts_ms)
    except IntegrityError:
        log.info("window signal for a deleted account %s dropped", aid)


def register() -> None:
    dispatcher.register("refresh", on_refresh)
    dispatcher.register("window", on_window)
