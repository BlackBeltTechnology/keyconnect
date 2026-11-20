"""Process wiring for accounts: one `Deps` per keyconnect-api process (tests install their own)."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import redis.asyncio
from keyconnect_plugin import basehost
from keyconnect_plugin import clock as kc_clock
from keyconnect_plugin.ledger import client as ledger_client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import settings as settings_mod
from ..identity import store as identity_store
from ..litellm_admin.client import LiteLLM
from . import connect_form
from .crypto import KeyRing
from .oauth import ProviderClient


@dataclass
class Deps:
    sessions: async_sessionmaker[AsyncSession]
    redis: redis.asyncio.Redis
    litellm: LiteLLM
    provider: ProviderClient
    ring: KeyRing
    clock: Callable[[], float] = time.time
    alerts: list[str] = field(default_factory=list)  # operator alert reasons raised (tests read them)
    # bounded refresh concurrency: a holder needs a second connection for `pending_refresh`
    refresh_slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(4))
    # `connect.allowedBaseHosts` (config file) and the resolver for user-entered endpoints (keyconnect_plugin.basehost)
    base_hosts: Callable[[], list[str]] = list
    resolver: Callable[[str], Awaitable[list[str]]] = basehost.resolve
    base_transport: Any = None  # httpx transport for `<api_base>/models` (tests)

    def now(self) -> float:
        return self.clock()

    def now_dt(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), UTC)


_state: dict[str, Any] = {}


def _clock(s: settings_mod.Settings) -> Callable[[], float]:
    if not s.test_clock:
        return time.time
    sync = ledger_client.connect_sync(s.redis_url)
    return lambda: kc_clock.now(sync)


def _test_private_hosts(s: settings_mod.Settings) -> frozenset[str]:
    """L2 overlays only: the fake OAuth app lives on the compose network (never honoured without the test clock)."""
    if not s.test_clock:
        return frozenset()
    return frozenset(h.strip() for h in s.test_outbound_private_hosts.split(",") if h.strip())


def get() -> Deps:
    d = _state.get("deps")
    if d is None:
        s = settings_mod.load()
        d = Deps(
            sessions=identity_store.sessions(),
            redis=ledger_client.connect(s.redis_url, timeout_s=5),
            litellm=LiteLLM(s.litellm_url, s.require("litellm_master_key")),
            provider=ProviderClient(private_hosts=_test_private_hosts(s)),
            ring=KeyRing.from_settings(s),
            clock=_clock(s),
            base_hosts=lambda: connect_form.allowed_base_hosts(s.config_file),
        )
        _state["deps"] = d
    return d  # type: ignore[no-any-return]


def set_deps(d: Deps | None) -> None:
    if d is None:
        _state.pop("deps", None)
    else:
        _state["deps"] = d
