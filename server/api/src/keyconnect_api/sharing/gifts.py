"""Gifts: create (from a yes), change (bound clamp), end (stop, duration, clamp, account gone, group change).

Every change is audited (share-requests "Gifts are audited"), notified to the receiver, keeps the
receiver's queue in line and is re-mirrored to redis-kc after the commit.
"""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from keyconnect_plugin.events import AppEventType
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, Ask, Gift
from . import mirror, notify, queue, rules, store


def snapshot(g: Gift) -> dict[str, Any]:
    return {
        "gift_id": str(g.id),
        "account_id": str(g.account_id),
        "giver": g.giver_id,
        "receiver": g.receiver_id,
        "amount": str(g.amount),
        "unit": g.unit,
        "ends_at": g.ends_at.isoformat() if g.ends_at else None,
    }


async def create(
    session: AsyncSession, a: Account, ask: Ask, amount: Decimal, now: datetime, actor: str, source: str
) -> Gift:
    secs = rules.DURATION_S[ask.duration]
    g = Gift(
        id=uuid.uuid4(),
        group_id=a.group_id,
        account_id=a.id,
        giver_id=a.owner_id,
        receiver_id=ask.asker_id,
        ask_id=ask.id,
        amount=amount,
        unit=rules.unit(a.plan),
        status="active",
        approved_at=now,
        ends_at=now + timedelta(seconds=secs) if secs else None,
    )
    session.add(g)
    await session.flush()
    audit.record(
        session,
        actor=actor,
        action="gift.create",
        source=source,
        object_type="gift",
        object_id=str(g.id),
        group_id=a.group_id,
        after=snapshot(g),
    )
    await queue.ensure(session, g.receiver_id)
    mirror.mark(session, gifts=[g.id], accounts=[a.id])
    return g


async def change(session: AsyncSession, g: Gift, amount: Decimal, actor: str, source: str, reason: str) -> None:
    before = snapshot(g)
    g.amount = amount
    audit.record(
        session,
        actor=actor,
        action="gift.change",
        source=source,
        object_type="gift",
        object_id=str(g.id),
        group_id=g.group_id,
        before=before,
        after=snapshot(g),
    )
    payload = {"gift_id": str(g.id), "account_id": str(g.account_id), "amount": str(amount), "unit": g.unit}
    await notify.emit(session, g.receiver_id, AppEventType.GIFT_CHANGED, {**payload, "reason": reason})
    mirror.mark(session, gifts=[g.id], accounts=[g.account_id])


async def end(
    session: AsyncSession, g: Gift, reason: str, now: datetime, actor: str, source: str, notify_giver: bool = True
) -> None:
    """End a live gift: it leaves the receiver's queue; receiver (and giver) are told."""
    if g.status == "ended":
        return
    before = snapshot(g)
    g.status, g.end_reason, g.ended_at = "ended", reason, now
    await session.flush()
    audit.record(
        session,
        actor=actor,
        action="gift.end",
        source=source,
        object_type="gift",
        object_id=str(g.id),
        group_id=g.group_id,
        before=before,
        after={**snapshot(g), "status": "ended", "reason": reason},
    )
    a = await session.get(Account, g.account_id)
    label = a.label if a else ""
    giver = await store.name(session, g.giver_id)
    receiver = await store.name(session, g.receiver_id)
    payload = {"gift_id": str(g.id), "account_id": str(g.account_id), "account_label": label, "reason": reason}
    await notify.emit(
        session,
        g.receiver_id,
        AppEventType.GIFT_ENDED,
        {
            **payload,
            "giver": {"user_id": g.giver_id, "name": giver},
            "text": f"{giver}'s gift on {label} ended. It left your queue.",
        },
    )
    if notify_giver:
        await notify.emit(
            session,
            g.giver_id,
            AppEventType.GIFT_ENDED,
            {
                **payload,
                "receiver": {"user_id": g.receiver_id, "name": receiver},
                "text": f"{receiver} no longer gets tokens from {label}",
            },
        )
    await queue.ensure(session, g.receiver_id)
    mirror.mark(session, gifts=[g.id], accounts=[g.account_id])


async def stop(session: AsyncSession, gift_id: uuid.UUID, user_id: str, now: datetime) -> Gift | None:
    """Owner stops a gift they give; None when it is not theirs or already ended."""
    g = (await session.execute(select(Gift).where(Gift.id == gift_id).with_for_update())).scalar_one_or_none()
    if g is None or g.giver_id != user_id or g.status == "ended":
        return None
    await end(session, g, "stopped", now, actor=user_id, source="app", notify_giver=False)
    return g


async def expire_due(session: AsyncSession, now: datetime) -> int:
    """Gifts past their duration end (the gateway already stopped serving them at `ends_ms`)."""
    q = select(Gift).where(Gift.status != "ended", Gift.ends_at.is_not(None), Gift.ends_at <= now).with_for_update()
    due = list((await session.execute(q)).scalars())
    for g in due:
        await end(session, g, "expired", now, actor="system", source="sharing")
    return len(due)
