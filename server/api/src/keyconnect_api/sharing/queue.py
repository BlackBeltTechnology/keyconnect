"""A person's queue in `queue_items` (share-requests "Your queue", "Reorder the queue").

`ensure` brings the stored order in line with the person's current own accounts and received gifts
(`rules.normalize_queue`), writes it when it changed and marks it for the redis-kc mirror. Call it after
any change of own accounts or gifts (exported as `keyconnect_api.sharing.refresh_queue`).
"""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, Gift, QueueItem, User
from . import mirror, rules


async def stored(session: AsyncSession, user_id: str) -> list[str]:
    rows = (
        await session.execute(select(QueueItem).where(QueueItem.user_id == user_id).order_by(QueueItem.position))
    ).scalars()
    return [mirror.item_str(r) for r in rows]


async def _current_sources(session: AsyncSession, user_id: str) -> tuple[list[str], list[str]]:
    own = (
        await session.execute(
            select(Account.id)
            .where(Account.owner_id == user_id, Account.status != "disconnected")
            .order_by(Account.connected_at, Account.id)
        )
    ).scalars()
    gifts = (
        await session.execute(
            select(Gift.id)
            .where(Gift.receiver_id == user_id, Gift.status != "ended")
            .order_by(Gift.approved_at, Gift.id)
        )
    ).scalars()
    return [str(a) for a in own], [str(g) for g in gifts]


async def _write(session: AsyncSession, user_id: str, items: list[str]) -> None:
    await session.execute(delete(QueueItem).where(QueueItem.user_id == user_id))
    for pos, item in enumerate(items, start=1):
        kind, _, ref = item.partition(":")
        session.add(
            QueueItem(
                user_id=user_id,
                position=pos,
                kind=kind,
                account_id=uuid.UUID(ref) if kind == "own" else None,
                gift_id=uuid.UUID(ref) if kind == "gift" else None,
            )
        )
    await session.flush()
    mirror.mark(session, users=[user_id])


async def _lock(session: AsyncSession, user_id: str) -> None:
    """Serialize queue writes per person (row lock on the user)."""
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())


async def ensure(session: AsyncSession, user_id: str) -> list[str]:
    await _lock(session, user_id)
    before = await stored(session, user_id)
    own, gifts = await _current_sources(session, user_id)
    items = rules.normalize_queue(before, own, gifts)
    if items != before:
        await _write(session, user_id, items)
    return items


async def reorder(session: AsyncSession, user_id: str, submitted: list[str]) -> list[str]:
    """Raises `rules.Invalid` and changes nothing unless `submitted` is a permutation with spare last."""
    current = await ensure(session, user_id)
    rules.check_order(current, submitted)
    if submitted != current:
        await _write(session, user_id, submitted)
    return submitted


async def clear(session: AsyncSession, user_id: str) -> None:
    """Group change: only own accounts and the (new) group's spare tokens remain."""
    await session.execute(delete(QueueItem).where(QueueItem.user_id == user_id))
    await session.flush()
    await ensure(session, user_id)
    mirror.mark(session, users=[user_id])
