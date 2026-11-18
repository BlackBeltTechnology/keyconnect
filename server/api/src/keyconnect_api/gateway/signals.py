"""Signal-stream dispatcher: `kc:stream:signals` -> handlers registered per `SignalKind` (shared, parent-approved).

Every replica reads with XREADGROUP (group `keyconnect-api`, consumer = host name). An entry is acked only after
its handler returned; a failed handler leaves it pending and it is retried on the next pending scan (own pending
list from "0" once per cycle, then a blocking read of new entries). An entry whose kind has no registered handler
stays pending (a later WP registers it); the producer's 24 h MINID trim removes it eventually. A malformed or
newer-version message of a known kind is logged and acked (events.py reader rule). Other replicas' pending
entries are not claimed: a refresh ask lost with a crashed replica is asked again by the plugin after 60 s.

WPs call `register(kind, handler)` before the service starts (WP-accounts: `refresh`, `window`).
"""

import asyncio
import logging
import socket
from collections.abc import Awaitable, Callable
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.events import CONSUMER_GROUP, SIGNAL_STREAM, Signal
from redis.exceptions import RedisError, ResponseError

log = logging.getLogger("keyconnect.gateway.signals")
Handler = Callable[[Signal], Awaitable[None]]
BATCH = 200
BLOCK_MS = 5000
RETRY_S = 1.0
_handlers: dict[str, Handler] = {}
_state: dict[str, Any] = {}


def register(kind: str, handler: Handler) -> None:
    _handlers[kind] = handler


def unregister(kind: str) -> None:
    _handlers.pop(kind, None)


class Dispatcher:
    def __init__(self, redis: aioredis.Redis, name: str | None = None, handlers: dict[str, Handler] | None = None):
        self.r = redis
        self.name = name or socket.gethostname()
        self.handlers = _handlers if handlers is None else handlers
        self._cursor: str | None = "0"  # pending scan position; None = scan done, read new entries

    async def setup(self) -> None:
        try:
            await self.r.xgroup_create(SIGNAL_STREAM, CONSUMER_GROUP, id="0", mkstream=True)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    async def _read(self, last_id: str, block_ms: int | None) -> list[tuple[str, dict[str, str]]]:
        got: Any = await self.r.xreadgroup(
            CONSUMER_GROUP, self.name, {SIGNAL_STREAM: last_id}, count=BATCH, block=block_ms
        )
        flat: list[Any] = [(i, f) for _, entries in got or [] for i, f in entries]
        gone = [i for i, f in flat if not f]  # pending ids trimmed meanwhile
        if gone:
            await self.r.xack(SIGNAL_STREAM, CONSUMER_GROUP, *gone)
        return [(i, f) for i, f in flat if f]

    async def _handle(self, entry_id: str, fields: dict[str, str]) -> None:
        handler = self.handlers.get(fields.get("kind", ""))
        if handler is None:
            return  # kept pending for the WP that will handle this kind
        try:
            sig = Signal.from_fields(fields)
        except (ValueError, TypeError, KeyError) as e:
            log.warning("signal %s skipped: %s", entry_id, e)
            await self.r.xack(SIGNAL_STREAM, CONSUMER_GROUP, entry_id)
            return
        try:
            await handler(sig)
        except Exception:
            log.exception("signal %s (%s) handler failed; retried later", entry_id, sig.kind)
            return
        await self.r.xack(SIGNAL_STREAM, CONSUMER_GROUP, entry_id)

    async def step(self, block_ms: int | None = BLOCK_MS) -> int:
        """Handle one batch: the next part of the own pending list, else new entries (blocking)."""
        if self._cursor is not None:
            entries = await self._read(self._cursor, None)
            if entries:
                self._cursor = entries[-1][0]
            else:
                self._cursor = None
        else:
            entries = []
        if self._cursor is None:
            entries = await self._read(">", block_ms)
            self._cursor = "0"
        for entry_id, fields in entries:
            await self._handle(entry_id, fields)
        return len(entries)

    async def run_forever(self) -> None:
        while True:
            try:
                await self.setup()
                while True:
                    await self.step()
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError):
                log.warning("signal dispatcher: retrying", exc_info=True)
            except Exception:
                log.exception("signal dispatcher failed; retrying")
            await asyncio.sleep(RETRY_S)


async def start() -> None:
    from keyconnect_plugin.ledger import client as ledger_client

    from .. import settings

    r = ledger_client.connect(settings.load().redis_url, timeout_s=30)
    _state["task"] = asyncio.get_running_loop().create_task(Dispatcher(r).run_forever(), name="signals")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
