"""Shared state that follows a user's group (identity): sharing ties, own accounts, owner notices.

Calls the frozen cross-WP functions `sharing.end_ties` and `sharing.notify.emit` (WP-sharing). Until
WP-sharing lands they are absent and skipped with a log line. Own accounts are paused/resumed/moved on
the `accounts` row only (`paused_by = "keyconnect"`); WP-accounts owns the deployment `kc_status` write
and the `kc:account` mirror and picks the row change up in its reconcile.
"""

import importlib
import logging
import uuid
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.events import AppEventType
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts import store as account_store
from ..db.models import Account, AccountCredential

log = logging.getLogger("keyconnect.identity")
_TOUCHED = "kc_identity_accounts"
_BATCH = "kc_identity_batch"
PAUSED_TEXT = "Your accounts are paused: your account needs exactly one group."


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


async def end_ties_with(session: AsyncSession, user_id: str, group_id: str) -> None:
    """An ask-only group was lost: only the gifts and asks between the user and that group's members end."""
    fn = _frozen("sharing", "end_ties_with")
    if fn is None:
        log.warning("sharing.end_ties_with not available; ties of %s with %s not ended", user_id, group_id)
        return
    await _maybe_await(fn(session, user_id, group_id))


async def apply_bounds(session: AsyncSession, group_id: str) -> None:
    """A group's new valid sharing rules: lowered bounds clamp stored limits and gifts (5.14, 5.86)."""
    fn = _frozen("sharing", "apply_bounds")
    if fn is None:
        log.warning("sharing.apply_bounds not available; group %s not clamped", group_id)
        return
    await _maybe_await(fn(session, group_id))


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
    accounts = list((await session.execute(q)).scalars())
    touch(session, [a.id for a in accounts])
    return accounts


def touch(session: AsyncSession, account_ids: list[uuid.UUID]) -> None:
    """Note accounts whose redis-kc copy must be rewritten after the commit (`remirror`)."""
    session.info.setdefault(_TOUCHED, set()).update(account_ids)


async def remirror(session: AsyncSession, redis: aioredis.Redis) -> None:
    """After the commit: rewrite the redis-kc copy of every account this session's effects touched."""
    ids: set[uuid.UUID] = session.info.pop(_TOUCHED, set())
    for aid in sorted(ids):
        a = await session.get(Account, aid, populate_existing=True)
        if a is not None:
            await account_store.mirror(redis, a, await session.get(AccountCredential, aid, populate_existing=True))


async def pause_owned(session: AsyncSession, user_id: str) -> int:
    """Pause the user's accounts: one `account.changed` state event per account and one owner notification
    (`accounts.paused`) for the batch."""
    paused: list[str] = []
    for a in await _owned(session, user_id):
        if a.status != "paused":
            a.status, a.paused_by = "paused", "keyconnect"
            await notify(
                session,
                user_id,
                AppEventType.ACCOUNT_CHANGED,
                {"account_id": str(a.id), "status": "paused", "paused_by": "keyconnect"},
            )
            paused.append(str(a.id))
    if paused:
        batch = session.info.setdefault(_BATCH, uuid.uuid4().hex)
        await notify(
            session,
            user_id,
            AppEventType.ACCOUNTS_PAUSED,
            {"account_ids": paused, "reason": "group_change", "text": PAUSED_TEXT},
            dedupe_key=f"accounts.paused:{user_id}:{batch}",
        )
    return len(paused)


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
