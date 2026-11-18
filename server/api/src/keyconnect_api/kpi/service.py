"""Process wiring of WP-kpi background work, registered in `services.py`: the request-stream consumer (every
replica), the daily 90-day purge, the model insight fetch and the cost cross-check (one replica each,
`kc:api:job:*` lock)."""

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, cast

import redis.asyncio as aioredis
from keyconnect_plugin.clock import OFFSET_KEY
from keyconnect_plugin.ledger import client as ledger_client
from keyconnect_plugin.ledger import keys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import crosscheck, insight, purge
from .consumer import Consumer

log = logging.getLogger("keyconnect.kpi")
Sessions = async_sessionmaker[AsyncSession]
PURGE_EVERY_S = 3600.0
INSIGHT_CHECK_S = 300.0
CROSS_CHECK_EVERY_S = 3600.0
WORK_MEM = "64MB"
_state: dict[str, Any] = {"sessions": None, "tasks": []}


def sessions() -> Sessions:
    made = _state["sessions"]
    if made is None:
        from ..identity import store

        return store.sessions()
    return cast(Sessions, made)


def set_sessions(made: Sessions | None) -> None:
    """Tests: install a session factory (or clear it)."""
    _state["sessions"] = made


@contextlib.asynccontextmanager
async def read_session() -> AsyncIterator[AsyncSession]:
    """A KPI read transaction with `work_mem` raised so percentile sorts stay in memory (P311 budget)."""
    async with sessions()() as s:
        await s.execute(text(f"SET LOCAL work_mem = '{WORK_MEM}'"))
        yield s


def redis() -> aioredis.Redis:
    """redis-kc for request handlers (the web-security runtime's client unless a test installed one)."""
    r = _state.get("redis")
    if r is None:
        from ..security import runtime

        return runtime.get().redis
    return cast(aioredis.Redis, r)


def set_test_deps(redis_client: aioredis.Redis | None, clock: Callable[[], float] | None) -> None:
    """Tests: install redis-kc and a clock (or clear them)."""
    _state["redis"], _state["clock"] = redis_client, clock


async def request_now() -> float:
    """Now for KPI requests (test clock aware)."""
    clock = _state.get("clock")
    return clock() if clock is not None else await now(redis())


def _settings() -> Any:
    from .. import settings

    return settings.load()


async def now(r: aioredis.Redis) -> float:
    """Wall clock, shifted by the L2 test clock when KEYCONNECT_TEST_CLOCK is on."""
    if _settings().test_clock:
        offset = await r.get(OFFSET_KEY)
        if offset is not None:
            return time.time() + int(offset) / 1000
    return time.time()


async def locked(r: aioredis.Redis, job: str, ttl_s: float, run: Callable[[], Awaitable[None]]) -> bool:
    """Run `run` on one replica per `ttl_s` (SET NX PX on `kc:api:job:<job>`)."""
    if not await r.set(keys.api_job_lock(job=job), uuid.uuid4().hex, nx=True, px=int(ttl_s * 1000)):
        return False
    await run()
    return True


async def _purge_loop(r: aioredis.Redis) -> None:
    while True:
        try:

            async def run() -> None:
                n = await purge.purge(sessions(), datetime.fromtimestamp(await now(r), UTC))
                log.info("request_events purge: %d rows", n)

            await locked(r, "kpi-purge", PURGE_EVERY_S - 60, run)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("request_events purge failed")
        await asyncio.sleep(PURGE_EVERY_S)


async def _insight_loop(r: aioredis.Redis) -> None:
    cfg = _settings()
    while True:
        try:

            async def run() -> None:
                now_ms = int(await now(r) * 1000)
                await insight.run_once(sessions(), now_ms, cfg.aa_api_key, insight.load_map(cfg.config_file))

            await locked(r, "aa-fetch", INSIGHT_CHECK_S - 10, run)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("model insight check failed")
        await asyncio.sleep(INSIGHT_CHECK_S)


async def _cross_check_loop(r: aioredis.Redis) -> None:
    url = _settings().litellm_spend_database_url
    while True:
        try:

            async def run() -> None:
                await crosscheck.run_once(sessions(), await now(r), url)

            await locked(r, "cost-cross-check", CROSS_CHECK_EVERY_S - 60, run)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("cost cross-check failed")
        await asyncio.sleep(CROSS_CHECK_EVERY_S)


async def start() -> None:
    url = _settings().redis_url
    stream_redis = ledger_client.connect(url, timeout_s=30)
    r = ledger_client.connect(url, timeout_s=5)
    _state["tasks"] = [
        asyncio.create_task(Consumer(stream_redis, sessions()).run_forever(), name="kpi-consumer"),
        asyncio.create_task(_purge_loop(r), name="kpi-purge"),
        asyncio.create_task(_insight_loop(r), name="kpi-insight"),
        asyncio.create_task(_cross_check_loop(r), name="kpi-cost-cross-check"),
    ]


async def stop() -> None:
    for task in _state.pop("tasks", []):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    _state["tasks"] = []
