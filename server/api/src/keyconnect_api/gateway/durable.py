"""Durable ledger state between Postgres and redis-kc (WP-gateway): cooldown persistence and rehydration.

Signal handlers on the shared dispatcher (`gateway.signals`):
- `cooldown`: `until_ms > 0` upserts the `cooldowns` row, `until_ms = 0` (cleared by a success) deletes it.
- `empty_output`: counted per account (`EMPTY_OUTPUT`, logged); not a cooldown (spike 2.14).
A signal for an unknown account is logged and acked, never retried.

Rehydration (gateway-runtime "Durable ledger state rehydrated from Postgres"): `cooldowns` rows still running are
written back to `kc:cool:*` (a live key is never overwritten); at start cooldowns and `kc:acct` are rewritten.
`watch` polls `kc:mirror:ready`; when it is gone (redis-kc restarted empty) it rewrites every durable mirror from
Postgres: cooldowns, accounts (`kc:acct`, limits), short names and model timeouts, gifts/queues/sharing (WP-sharing),
then membership and rules (WP-sync), whose rehydrate sets `kc:mirror:ready` last, so the gate state is back before
readiness. Pins and reservations are ephemeral and never restored.
"""

import asyncio
import contextlib
import json
import logging
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.events import Signal
from keyconnect_plugin.ledger import keys
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import Account, AccountCredential, Cooldown
from . import signals

log = logging.getLogger("keyconnect.gateway.durable")
Sessions = async_sessionmaker[AsyncSession]
WATCH_S = 2.0
EMPTY_OUTPUT: Counter[str] = Counter()
_state: dict[str, Any] = {}


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC)


def _account(sig: Signal) -> uuid.UUID | None:
    try:
        return uuid.UUID(sig.account_id)
    except ValueError:
        log.warning("%s signal for a non-UUID account %r dropped", sig.kind, sig.account_id)
        return None


async def persist_cooldown(sessions: Sessions, sig: Signal) -> None:
    aid = _account(sig)
    if aid is None:
        return
    async with sessions() as s, s.begin():
        if not sig.until_ms:
            await s.execute(delete(Cooldown).where(Cooldown.account_id == aid))
            return
        row = {
            "account_id": aid,
            "until": _dt(sig.until_ms),
            "reason": sig.reason or "",
            "streak_429": sig.streak_429 or 0,
            "streak_5xx": sig.streak_5xx or 0,
            "updated_at": _dt(sig.ts_ms),
        }
        stmt = insert(Cooldown).values(**row)
        upd = {k: stmt.excluded[k] for k in row if k != "account_id"}
        # an older signal (redelivered) never overwrites a newer one
        await s.execute(
            stmt.on_conflict_do_update(
                index_elements=[Cooldown.account_id], set_=upd, where=Cooldown.updated_at <= stmt.excluded.updated_at
            )
        )


async def count_empty_output(sig: Signal) -> None:
    EMPTY_OUTPUT[sig.account_id] += 1
    log.info(
        "empty output from account %s (request %s, %d so far)",
        sig.account_id,
        sig.request_id,
        EMPTY_OUTPUT[sig.account_id],
    )


async def rehydrate_cooldowns(r: aioredis.Redis, sessions: Sessions, now_ms: int) -> int:
    async with sessions() as s:
        rows = list((await s.execute(select(Cooldown).where(Cooldown.until > _dt(now_ms)))).scalars())
    n = 0
    for c in rows:
        k = keys.cooldown(account_id=str(c.account_id))
        if await r.exists(k):
            continue
        last = int(c.updated_at.timestamp() * 1000)
        fields: dict[Any, Any] = {
            "until_ms": int(c.until.timestamp() * 1000),
            "reason": c.reason,
            "streak_429": c.streak_429,
            "streak_5xx": c.streak_5xx,
            "last_ms": last,
            "last_429_ms": last if c.streak_429 else 0,
            "last_5xx_ms": last if c.streak_5xx else 0,
        }
        p = r.pipeline(transaction=True)
        p.hset(k, mapping=fields)
        p.expire(k, keys.SPECS["cooldown"].ttl_s or 0)
        await p.execute()
        n += 1
    return n


async def rehydrate_accounts(r: aioredis.Redis, sessions: Sessions) -> int:
    from ..accounts import shared, store

    async with sessions() as s:
        rows = (await s.execute(select(Account, AccountCredential).outerjoin(AccountCredential))).all()
    for a, cred in rows:
        await store.mirror(r, a, cred)
    async with sessions() as s:
        await shared.mirror_caps(s, r)  # D18: shared providers listed in each live group with its cap
    return len(rows)


async def rehydrate_model_settings(r: aioredis.Redis, sessions: Sessions) -> None:
    """Short names and model timeouts (admin plugin, settings file) for the gateway's pre-call hook."""
    from ..accounts import route_settings

    async with sessions() as s:
        short = await route_settings.load(s, route_settings.SHORT_NAMES)
        models = await route_settings.load(s, route_settings.MODEL_KEY)
    await r.set(keys.cfg_short_names(), json.dumps(short, sort_keys=True))
    await r.set(keys.cfg_model_settings(), json.dumps(models, sort_keys=True))


async def _sharing() -> int:
    from ..sharing import sweep

    return await sweep.remirror_all()


async def _identity(r: aioredis.Redis, sessions: Sessions) -> int:
    from ..identity import mirror

    async with sessions() as s:
        return await mirror.rehydrate(r, s)


async def rehydrate_all(
    r: aioredis.Redis,
    sessions: Sessions,
    now_ms: int,
    sharing: Callable[[], Awaitable[int]] = _sharing,
) -> dict[str, int]:
    out = {"cooldowns": await rehydrate_cooldowns(r, sessions, now_ms)}
    out["accounts"] = await rehydrate_accounts(r, sessions)
    await rehydrate_model_settings(r, sessions)
    out["sharing"] = await sharing()
    out["membership"] = await _identity(r, sessions)  # sets kc:mirror:ready: last
    return out


async def watch_step(r: aioredis.Redis, sessions: Sessions, now_ms: int, **kw: Any) -> dict[str, int] | None:
    if await r.exists(keys.mirror_ready()):
        return None
    out = await rehydrate_all(r, sessions, now_ms, **kw)
    log.warning("redis-kc came back empty: rehydrated %s", out)
    return out


def register(sessions: Sessions) -> None:
    async def on_cooldown(sig: Signal) -> None:
        try:
            await persist_cooldown(sessions, sig)
        except IntegrityError:
            log.info("cooldown signal for an unknown account %s dropped", sig.account_id)

    signals.register("cooldown", on_cooldown)
    signals.register("empty_output", count_empty_output)


async def _watch(r: aioredis.Redis, sessions: Sessions) -> None:
    import time

    while True:
        await asyncio.sleep(WATCH_S)
        try:
            await watch_step(r, sessions, int(time.time() * 1000))
        except Exception:
            log.warning("ledger rehydration check failed; retrying", exc_info=True)


async def start() -> None:
    import time

    from keyconnect_plugin.ledger import client as ledger_client

    from .. import settings
    from ..identity import store as identity_store

    sessions = identity_store.sessions()
    r = ledger_client.connect(settings.load().redis_url, timeout_s=30)
    register(sessions)
    n = await rehydrate_cooldowns(r, sessions, int(time.time() * 1000))
    m = await rehydrate_accounts(r, sessions)  # identity's start already set ready: redis-kc may have been flushed
    await rehydrate_model_settings(r, sessions)
    log.info("rehydrated: %d cooldowns, %d accounts", n, m)
    _state["task"] = asyncio.get_running_loop().create_task(_watch(r, sessions), name="ledger-rehydrate")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
