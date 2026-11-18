"""Shared state that follows a user's group (identity): sharing ties, own accounts, owner notices.

Calls the frozen cross-WP functions `sharing.end_ties` and `sharing.notify.emit` (WP-sharing). Until
WP-sharing lands they are absent and skipped with a log line. Own accounts are paused/resumed/moved on
the `accounts` row only (`paused_by = "keyconnect"`); WP-accounts owns the deployment `kc_status` write
and the `kc:account` mirror and picks the row change up in its reconcile.
"""

import importlib
import logging
from typing import Any

from keyconnect_plugin.events import AppEventType
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account

log = logging.getLogger("keyconnect.identity")


def _frozen(module: str, name: str) -> Any:
    try:
        return getattr(importlib.import_module(f"keyconnect_api.{module}"), name)
    except (ImportError, AttributeError):
        return None


async def _maybe_await(value: Any) -> None:
    if hasattr(value, "__await__"):
        await value


async def end_ties(session: AsyncSession, user_id: str, reason: str) -> None:
    fn = _frozen("sharing", "end_ties")
    if fn is None:
        log.warning("sharing.end_ties not available; ties of %s not ended (%s)", user_id, reason)
        return
    await _maybe_await(fn(session, user_id, reason))


async def notify(
    session: AsyncSession, user_id: str, type_: AppEventType, payload: dict[str, Any], dedupe_key: str | None = None
) -> None:
    fn = _frozen("sharing.notify", "emit")
    if fn is None:
        log.info("notify.emit not available; %s for %s dropped", type_, user_id)
        return
    await _maybe_await(fn(session, user_id, type_, payload, dedupe_key))


async def _owned(session: AsyncSession, user_id: str) -> list[Account]:
    q = select(Account).where(Account.owner_id == user_id, Account.status.notin_(("removed", "disconnected")))
    return list((await session.execute(q)).scalars())


async def pause_owned(session: AsyncSession, user_id: str) -> int:
    n = 0
    for a in await _owned(session, user_id):
        if a.status != "paused":
            a.status, a.paused_by = "paused", "keyconnect"
            await notify(
                session,
                user_id,
                AppEventType.ACCOUNT_CHANGED,
                {"account_id": str(a.id), "status": "paused", "paused_by": "keyconnect"},
            )
            n += 1
    return n


async def resume_owned(session: AsyncSession, user_id: str, group_id: str) -> int:
    n = 0
    for a in await _owned(session, user_id):
        a.group_id = group_id
        if a.status == "paused" and a.paused_by == "keyconnect":
            a.status, a.paused_by = "active", None
            await notify(session, user_id, AppEventType.ACCOUNT_CHANGED, {"account_id": str(a.id), "status": "active"})
            n += 1
    return n


async def move_owned(session: AsyncSession, user_id: str, group_id: str) -> int:
    accounts = await _owned(session, user_id)
    for a in accounts:
        a.group_id = group_id
    return len(accounts)
