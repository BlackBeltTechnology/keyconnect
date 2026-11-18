"""Process wiring for sharing: one `Deps` per keyconnect-api process (tests install their own), and the
background sweeper (ask expiry, gift duration end, 14-day app event purge, full redis-kc re-mirror)."""

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import redis.asyncio
from keyconnect_plugin import clock as kc_clock
from keyconnect_plugin.ledger import client as ledger_client
from keyconnect_plugin.ledger.ops import Ledger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import settings as settings_mod
from ..identity import store as identity_store

log = logging.getLogger("keyconnect.sharing")


@dataclass
class Deps:
    sessions: async_sessionmaker[AsyncSession]
    redis: redis.asyncio.Redis
    clock: Callable[[], float] = time.time

    def now(self) -> float:
        return self.clock()

    def now_dt(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), UTC)

    def now_ms(self) -> int:
        return int(self.clock() * 1000)

    def ledger(self) -> Ledger:
        return Ledger(self.redis)


_state: dict[str, Any] = {}


def _clock(s: settings_mod.Settings) -> Callable[[], float]:
    if not s.test_clock:
        return time.time
    sync = ledger_client.connect_sync(s.redis_url)
    return lambda: kc_clock.now(sync)


def get() -> Deps:
    d = _state.get("deps")
    if d is None:
        s = settings_mod.load()
        d = Deps(
            sessions=identity_store.sessions(),
            redis=ledger_client.connect(s.redis_url, timeout_s=5),
            clock=_clock(s),
        )
        _state["deps"] = d
    return d  # type: ignore[no-any-return]


def now_dt() -> datetime:
    """The sharing clock (test clock in tests); wall clock when sharing is not wired (other WPs' tests)."""
    try:
        return get().now_dt()
    except Exception:
        return datetime.now(UTC)


def set_deps(d: Deps | None) -> None:
    if d is None:
        _state.pop("deps", None)
    else:
        _state["deps"] = d


async def start(interval_s: float = 60) -> None:
    from . import sweep

    await sweep.remirror_all()
    _state["task"] = asyncio.create_task(sweep.run_forever(interval_s), name="sharing-sweep")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
