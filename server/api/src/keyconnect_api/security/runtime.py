"""Process-wide handles of the web-security code (settings, redis-kc, Postgres, OIDC) and its clock.

Built lazily from settings; tests install their own with `set_runtime`. The clock honours the L2 test clock
(`kc:test:clock_offset_ms`) only when `KEYCONNECT_TEST_CLOCK` is on.
"""

import time
from dataclasses import dataclass
from typing import cast

import redis.asyncio as aioredis
from keyconnect_plugin.clock import OFFSET_KEY
from keyconnect_plugin.ledger import client as ledger_client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import settings as settings_mod
from .oidc import OIDC


@dataclass
class Runtime:
    settings: settings_mod.Settings
    redis: aioredis.Redis
    oidc: OIDC
    db_factory: async_sessionmaker[AsyncSession] | None = None  # None: the identity store's (lazy)

    @property
    def db(self) -> async_sessionmaker[AsyncSession]:
        if self.db_factory is None:
            from ..identity import store

            return store.sessions()
        return self.db_factory

    async def now(self) -> float:
        if self.settings.test_clock:
            offset = await self.redis.get(OFFSET_KEY)
            if offset is not None:
                return time.time() + int(offset) / 1000
        return time.time()


_state: dict[str, Runtime | None] = {"rt": None}


def get() -> Runtime:
    rt = _state["rt"]
    if rt is None:
        s = settings_mod.load()
        rt = Runtime(s, ledger_client.connect(s.redis_url), OIDC(s))
        _state["rt"] = rt
    return cast(Runtime, rt)


def set_runtime(rt: Runtime | None) -> None:
    _state["rt"] = rt
