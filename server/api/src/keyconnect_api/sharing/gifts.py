"""Gifts: create (from a yes), change (bound clamp), end (stop, duration, clamp, account gone, group change).

Every change is audited (share-requests "Gifts are audited"), notified to the receiver, keeps the
receiver's queue in line and is re-mirrored to redis-kc after the commit.
"""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from keyconnect_plugin.events import AppEventType
from keyconnect_plugin.ledger import keys
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, Ask, Gift, User
from . import mirror, notify, queue, rules, service, store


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
    secs = rules.DURATION_S[rules.duration_api(ask.duration)]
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
    name = await store.shown(session, a) if a else ""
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
            "text": f"{giver}'s gift on {name} ended. It left your queue.",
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
                "text": f"{receiver} no longer gets tokens from {name}",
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


async def check_almost_gone(session: AsyncSession, now: datetime) -> int:
    """Percent gifts whose receiver turned "Tokens someone gives you are almost gone" on: notify once per
    window reset when the gift is 80% used in the window closest to exhaustion (redis-kc attribution)."""
    r = service.get().redis
    q = (
        select(Gift, User.notification_prefs)
        .join(User, User.id == Gift.receiver_id)
        .where(Gift.status == "active", Gift.unit == "pct")
        .with_for_update(of=Gift, skip_locked=True)
    )
    n = 0
    for g, prefs in list((await session.execute(q)).all()):
        if not (prefs or {}).get("gift_almost_gone", False):
            continue
        aid = str(g.account_id)
        used: dict[str, tuple[float, int]] = {}
        for raw in await r.smembers(keys.account_windows(account_id=aid)):
            w = raw.decode() if isinstance(raw, bytes) else str(raw)
            reset = int(await r.hget(keys.window(account_id=aid, window=w), "reset_ms") or 0)
            val = await r.hget(keys.attribution(account_id=aid, window=w, reset_ms=str(reset)), f"gift:{g.id}")
            used[w] = (float(val or 0), reset)
        hit = rules.almost_gone(float(g.amount), used, g.almost_gone_notified or {})
        if hit is None:
            continue
        w, reset = hit
        g.almost_gone_notified = {**(g.almost_gone_notified or {}), w: reset}
        payload = {"gift_id": str(g.id), "account_id": aid, "window": w, "used_pct": used[w][0]}
        await notify.emit(
            session, g.receiver_id, AppEventType.GIFT_ALMOST_GONE, payload, dedupe_key=f"almost:{g.id}:{w}:{reset}"
        )
        n += 1
    return n


async def expire_due(session: AsyncSession, now: datetime) -> int:
    """Gifts past their duration end (the gateway already stopped serving them at `ends_ms`)."""
    q = select(Gift).where(Gift.status != "ended", Gift.ends_at.is_not(None), Gift.ends_at <= now).with_for_update()
    due = list((await session.execute(q)).scalars())
    for g in due:
        await end(session, g, "expired", now, actor="system", source="sharing")
    return len(due)
