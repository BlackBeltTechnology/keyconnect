"""Asks and answers (share-requests "Ask someone for tokens" .. "Notification answers check the room").

Errors are `Refused(status, message)`: 400 for values the rules never allow, 404 for an account the caller
cannot see (other group, unknown), 409 for state that may change (room, open asks, account state).
An approval locks the account row, so concurrent approvals never exceed the room left to give.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from keyconnect_plugin.events import AppEventType
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, Ask, Gift, QueueItem
from . import gifts, notify, rules, store


@dataclass
class Refused(Exception):
    status: int
    message: str


NOT_AVAILABLE = "Not available right now"
PAUSED_BY_ADMIN = "Paused by an admin"
NO_ROOM_TO_ASK = "Not enough room to ask"
SAID_NO = "They said no less than a day ago"
NO_ROOM_TO_GIVE = "Not enough room left to give"


async def said_no_recently(session: AsyncSession, asker: str, account_id: uuid.UUID, now: datetime) -> bool:
    """The owner answered "No thanks" to this asker for this account less than a day ago."""
    last_no = (
        await session.execute(
            select(func.max(Ask.answered_at)).where(
                Ask.asker_id == asker, Ask.account_id == account_id, Ask.status == "no"
            )
        )
    ).scalar_one_or_none()
    return last_no is not None and now - last_no < timedelta(seconds=rules.NO_REPEAT_AFTER_NO_S)


def why_not_askable(a: Account) -> str | None:
    """Account state that blocks an ask (or None)."""
    if not rules.has_gifts(a.plan):
        return "This account has no gifts"
    if a.admin_disabled or a.admin_removed or (a.status == "paused" and a.paused_by == "admin"):
        return PAUSED_BY_ADMIN
    if a.status == "admin_disabled":
        return PAUSED_BY_ADMIN
    if a.status == "needs_login":
        return "Needs sign-in"
    if a.status != "active":
        return NOT_AVAILABLE
    return None


async def _visible_account(
    session: AsyncSession, account_id: uuid.UUID, group_id: str, lock: bool, asker: str | None = None
) -> Account:
    """An account of `group_id`, or (with `asker`) of a group linked to the asker by an ask-only membership."""
    a = await (store.lock_account(session, account_id) if lock else session.get(Account, account_id))
    if a is None or a.status == "disconnected" or a.owner_id is None:  # group accounts: spare tokens only (D24)
        raise Refused(404, "No such account in your group")
    home = await store.group_of(session, a.owner_id)
    if home is None or a.group_id != home:
        raise Refused(404, "No such account in your group")
    if home != group_id and not (asker and await store.linked(session, asker, a.owner_id)):
        raise Refused(404, "No such account in your group")
    return a


async def _expire_stale(session: AsyncSession, now: datetime, **where: Any) -> list[Ask]:
    """Open asks past their expiry become `expired` (the asker sees "No answer" and may ask again)."""
    q = select(Ask).where(Ask.status == "open", Ask.expires_at <= now).with_for_update(skip_locked=True)
    for k, v in where.items():
        q = q.where(getattr(Ask, k) == v)
    stale = list((await session.execute(q)).scalars())
    for ask in stale:
        await close(session, ask, "expired", now)
    return stale


async def close(session: AsyncSession, ask: Ask, reason: str, now: datetime) -> None:
    """Close an open ask (expired, account_disconnected, group_change); the asker is told."""
    ask.status = "expired" if reason == "expired" else "closed"
    ask.close_reason, ask.answered_at = reason, now
    await session.flush()
    await notify.emit(session, ask.asker_id, AppEventType.ASK_CLOSED, {"ask_id": str(ask.id), "reason": reason})
    await notify.emit(session, ask.owner_id, AppEventType.ASK_CLOSED, {"ask_id": str(ask.id), "reason": reason})


async def create(
    session: AsyncSession,
    asker: str,
    group_id: str,
    account_id: uuid.UUID,
    amount: Decimal,
    duration: str,
    message: str | None,
    now: datetime,
) -> Ask:
    a = await _visible_account(session, account_id, group_id, lock=False, asker=asker)
    group_id = a.group_id or group_id  # the owner's group: its rules apply, its owner answers (ask-only groups)
    if a.owner_id == asker:
        raise Refused(400, "You can't ask for your own account")
    if not rules.has_gifts(a.plan):
        raise Refused(400, "This account has no gifts")
    blocked = why_not_askable(a)
    if blocked:
        raise Refused(409, blocked)
    r = await store.group_rules(session, group_id)
    try:
        rules.check_ask_amount(amount, r, a.plan, a.weekly_budget_usd)
        text = rules.clean_message(message)
    except rules.Invalid as e:
        raise Refused(400, str(e)) from None
    room_left = await store.room(session, a, r)
    if not rules.room_ok(room_left, a.plan, a.weekly_budget_usd):
        raise Refused(409, NO_ROOM_TO_ASK)
    await _expire_stale(session, now, asker_id=asker)
    open_q = select(Ask).where(Ask.asker_id == asker, Ask.status == "open")
    mine = list((await session.execute(open_q)).scalars())
    if any(x.account_id == a.id for x in mine):
        raise Refused(409, "You already asked for this account")
    if len(mine) >= rules.MAX_OPEN_ASKS:
        raise Refused(409, "You have 5 open asks. Wait for an answer first")
    if await said_no_recently(session, asker, a.id, now):
        raise Refused(409, SAID_NO)
    ask = Ask(
        id=uuid.uuid4(),
        group_id=group_id,
        account_id=a.id,
        asker_id=asker,
        owner_id=a.owner_id,
        amount=amount,
        unit=rules.unit(a.plan),
        duration=rules.duration_db(duration),
        message=text,
        status="open",
        expires_at=now + timedelta(days=int(r["askExpiryDays"])),
        created_at=now,
    )
    try:
        async with session.begin_nested():
            session.add(ask)
            await session.flush()
    except IntegrityError:
        raise Refused(409, "You already asked for this account") from None
    await notify.emit(session, ask.owner_id, AppEventType.ASK_RECEIVED, await received_payload(session, ask, a, r))
    return ask


async def received_payload(session: AsyncSession, ask: Ask, a: Account, r: dict[str, Any]) -> dict[str, Any]:
    """Owner notification: "Yes, give N%" (asked amount capped by the room), "Open", "Later"; under one
    step of room: "Not enough room left to give" instead of the Yes action."""
    room_left = await store.room(session, a, r)
    ok = rules.room_ok(room_left, a.plan, a.weekly_budget_usd)
    asker = await store.name(session, ask.asker_id)
    label = await store.label(session, a)
    name = await store.shown(session, a)
    actions = rules.ask_actions(ask.amount, room_left, a.plan, a.weekly_budget_usd)
    return {
        "ask_id": str(ask.id),
        "asker": {"user_id": ask.asker_id, "name": asker},
        "account_id": str(a.id),
        "account_label": a.label,
        "amount": str(ask.amount),
        "unit": ask.unit,
        "duration": rules.duration_api(ask.duration),
        "window_label": label,
        "room_ok": ok,
        "max_give": str(rules.max_give(room_left, a.plan, a.weekly_budget_usd)),
        "note": None if ok else NO_ROOM_TO_GIVE,
        "actions": actions,
        "text": f"{asker} asks: can I get {rules.fmt_amount(ask.amount, ask.unit)} of your {name} {label}?",
    }


async def answer(
    session: AsyncSession,
    owner: str,
    group_id: str,
    ask_id: uuid.UUID,
    yes: bool,
    amount: Decimal | None,
    now: datetime,
) -> tuple[Ask, Gift | None]:
    peek = (await session.execute(select(Ask.account_id, Ask.owner_id).where(Ask.id == ask_id))).first()
    if peek is None or peek.owner_id != owner:
        raise Refused(404, "No such ask")
    # Lock order account -> ask, as disconnect and account_gone take it (else they deadlock with a Yes).
    await store.lock_account(session, peek.account_id)
    q = select(Ask).where(Ask.id == ask_id).with_for_update().execution_options(populate_existing=True)
    ask = (await session.execute(q)).scalar_one()
    if ask.status == "open" and ask.expires_at <= now:
        await close(session, ask, "expired", now)  # the caller commits this even on refusal
    if ask.status != "open":
        raise Refused(409, "This ask can no longer be answered")
    asker_home = await store.group_of(session, ask.asker_id)
    if ask.group_id != group_id or asker_home is None:
        raise Refused(409, "This ask can no longer be answered")
    if asker_home != group_id and not await store.linked(session, ask.asker_id, owner):
        raise Refused(409, "This ask can no longer be answered")
    if not yes:
        ask.status, ask.answered_at = "no", now
        audit.record(
            session,
            actor=owner,
            action="ask.answer",
            source="app",
            object_type="ask",
            object_id=str(ask.id),
            group_id=ask.group_id,
            before={"status": "open"},
            after={"status": "no"},
        )
        await notify.emit(session, ask.asker_id, AppEventType.ASK_ANSWERED, {"ask_id": str(ask.id), "answer": "no"})
        return ask, None
    a = await _visible_account(session, ask.account_id, group_id, lock=True)
    blocked = why_not_askable(a)
    if blocked:
        raise Refused(409, blocked)
    r = await store.group_rules(session, group_id)
    give = ask.amount if amount is None else amount
    if not rules.is_step(give, rules.step(a.plan, a.weekly_budget_usd)) or give > ask.amount:
        raise Refused(400, "Pick an amount in steps of 5%, at most the asked amount")
    room_left = await store.room(session, a, r)
    if give > rules.max_give(room_left, a.plan, a.weekly_budget_usd):
        raise Refused(409, NO_ROOM_TO_GIVE)
    g = await gifts.create(session, a, ask, give, now, actor=owner, source="app")
    ask.status, ask.answered_at, ask.gift_id = "yes", now, g.id
    audit.record(
        session,
        actor=owner,
        action="ask.answer",
        source="app",
        object_type="ask",
        object_id=str(ask.id),
        group_id=ask.group_id,
        before={"status": "open"},
        after={"status": "yes", "gift_id": str(g.id), "amount": str(give)},
    )
    await notify.emit(session, ask.asker_id, AppEventType.ASK_ANSWERED, await yes_payload(session, ask, g, a))
    return ask, g


async def queue_position(session: AsyncSession, user_id: str, gift_id: uuid.UUID) -> int | None:
    q = select(QueueItem.position).where(QueueItem.user_id == user_id, QueueItem.gift_id == gift_id)
    return (await session.execute(q)).scalar_one_or_none()


async def yes_payload(session: AsyncSession, ask: Ask, g: Gift, a: Account) -> dict[str, Any]:
    giver = await store.name(session, ask.owner_id)
    label = await store.label(session, a)
    pos = await queue_position(session, ask.asker_id, g.id)
    return {
        "ask_id": str(ask.id),
        "answer": "yes",
        "gift_id": str(g.id),
        "account_id": str(a.id),
        "account_label": a.label,
        "owner": {"user_id": a.owner_id, "name": giver},
        "amount": str(g.amount),
        "unit": g.unit,
        "window_label": label,
        "queue_position": pos,
        "title": f"{giver} said yes",
        "text": f"You get {rules.fmt_amount(g.amount, g.unit)} of {await store.shown(session, a)} {label}. "
        f"It's number {pos} in your queue.",
    }


async def close_for_account(session: AsyncSession, account_id: uuid.UUID, reason: str, now: datetime) -> int:
    q = select(Ask).where(Ask.account_id == account_id, Ask.status == "open").with_for_update()
    rows = list((await session.execute(q)).scalars())
    for ask in rows:
        await close(session, ask, reason, now)
    return len(rows)


async def close_for_user(session: AsyncSession, user_id: str, reason: str, now: datetime) -> int:
    """The user's own open asks and open asks to the user's accounts."""
    q = select(Ask).where(Ask.status == "open", (Ask.asker_id == user_id) | (Ask.owner_id == user_id)).with_for_update()
    rows = list((await session.execute(q)).scalars())
    for ask in rows:
        await close(session, ask, reason, now)
    return len(rows)


async def close_between(session: AsyncSession, a: str, b: str, reason: str, now: datetime) -> int:
    """Open asks between two people, either direction."""
    q = (
        select(Ask)
        .where(
            Ask.status == "open",
            ((Ask.asker_id == a) & (Ask.owner_id == b)) | ((Ask.asker_id == b) & (Ask.owner_id == a)),
        )
        .with_for_update()
    )
    rows = list((await session.execute(q)).scalars())
    for ask in rows:
        await close(session, ask, reason, now)
    return len(rows)


async def expire_due(session: AsyncSession, now: datetime) -> int:
    return len(await _expire_stale(session, now))
