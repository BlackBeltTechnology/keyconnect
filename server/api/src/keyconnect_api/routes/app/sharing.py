"""Desktop class: sharing settings, gifts, queue, asks and answers (share-requests). WP-sharing.

Everything is checked inside the caller's group from the membership store; approvals are checked and
recorded in one transaction; amounts are percent (step 5) or USD per rolling 7 days (step $5).
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...auth import AppUser, Principal
from ...errors import Code, KeyConnectError
from ...sharing import asks as asks_mod
from ...sharing import gifts as gifts_mod
from ...sharing import hooks, low, rules, service, views
from ...sharing import queue as queue_mod
from ...sharing import settings as settings_mod
from ...sharing.asks import Refused
from ..common import Duration, Person, StrictBody, Unit

router = APIRouter()


class SharingSettings(StrictBody):
    """Partial update: a field left out (None) keeps its stored value; the answer holds every field."""

    sharing_enabled: bool | None = None  # "Let my group use it"
    limit_pct: int | None = Field(default=None, ge=10, le=100, multiple_of=5)  # "Don't let others go over"
    leftovers_enabled: bool | None = None  # "Give away what I won't use" (percent plans only)


class GiftOut(BaseModel):
    gift_id: uuid.UUID
    account_id: uuid.UUID
    account_label: str  # the owner's account name
    provider_name: str  # "Claude"
    giver: Person
    receiver: Person
    amount: Decimal
    unit: Unit
    window_label: str
    status: Literal["active", "paused"]
    left_pct: float | None  # "left for you"
    used_pct: float | None
    reset_at: str | None
    ends_at: str | None


class Gifts(BaseModel):
    received: list[GiftOut]
    given: list[GiftOut]


class QueueItem(BaseModel):
    kind: Literal["own", "gift", "spare"]
    account_id: uuid.UUID | None = None
    gift_id: uuid.UUID | None = None
    new: bool = False  # newly approved gift


class SpareAccount(BaseModel):
    account_id: uuid.UUID
    label: str  # the owner's account name
    provider_name: str  # "Claude"
    owner: Person
    left_pct: float | None  # left for the group now; None = usage unknown or signed out
    needs_sign_in: bool  # "Signed out"


class RunningLow(BaseModel):
    kind: Literal["low", "out"]  # "<N>% left this <window>" / "Out of tokens"
    left_pct: int
    window: str | None
    window_label: str  # "week", "5-hour window", "day", "month"
    reset_ms: int | None


class Queue(BaseModel):
    items: list[QueueItem]  # `spare` last unless `spare_movable`
    spare_movable: bool = False  # the group lets members move the spare tokens (sharing rule `spareMovable`)
    spare: list[SpareAccount] = []  # what the spare tokens hold: other members' shared accounts, most room first
    low: RunningLow | None = None  # running low before the spare tokens


class QueueOrder(StrictBody):
    items: list[QueueItem]  # exact permutation of the current queue, spare last unless movable; else 400


class AskableAccount(BaseModel):
    account_id: uuid.UUID
    label: str  # the owner's account name
    provider_name: str  # "Claude"
    owner: Person
    unit: Unit
    window_label: str
    max_amount: Decimal  # biggest gift (percent or USD)
    can_ask: bool
    reason: str | None  # "Asked for N%", "Paused by an admin", "Not available right now", ...
    left_pct: float  # room left to ask for: the owner's limit minus gifts given, percent of the account (sorting)
    group_name: str | None = None  # the owner's group when it is an ask-only link ("design · ask only")
    ask_only: bool = False
    last_asked_at: str | None = None  # the caller's latest ask on this account (sorting: newest first)


class AskCreate(StrictBody):
    account_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    duration: Duration = "1w"
    message: str | None = None  # plain text, at most 200 characters after cleaning (else 400)


class AskOut(BaseModel):
    ask_id: uuid.UUID
    account_id: uuid.UUID
    account_label: str  # the owner's account name
    provider_name: str  # "Claude"
    asker: Person
    owner: Person
    amount: Decimal
    unit: Unit
    duration: Duration
    window_label: str
    message: str | None
    status: Literal["open", "yes", "no", "expired", "closed"]
    created_at: str
    max_give: Decimal | None  # incoming only: min(biggest gift, limit - given), rounded down to the step
    room_ok: bool | None  # incoming only: False -> "Not enough room left to give"


class Asks(BaseModel):
    incoming: list[AskOut]  # "People asking you"
    outgoing: list[AskOut]  # "You asked"


class AskAnswer(StrictBody):
    answer: Literal["yes", "no"]
    amount: Decimal | None = None  # yes: may be lowered from the asked amount


class AskAnswered(BaseModel):
    ask: AskOut
    gift: GiftOut | None


_CODES = {400: Code.BAD_REQUEST, 404: Code.NOT_FOUND, 409: Code.CONFLICT}
NEW_GIFT = timedelta(hours=24)


def _error(e: Refused) -> KeyConnectError:
    return KeyConnectError(e.status, _CODES.get(e.status, Code.BAD_REQUEST), e.message)


@asynccontextmanager
async def _tx() -> AsyncIterator[AsyncSession]:
    """One transaction per call. A refusal still commits work done before it (expiries), then answers the
    error; the answer is sent after the redis-kc mirror and pub/sub of the commit are written."""
    async with service.get().sessions() as s:
        try:
            yield s
            await s.commit()
        except Refused as e:
            await s.commit()
            await hooks.settle(s)
            raise _error(e) from None
        await hooks.settle(s)


def _group(who: Principal) -> str:
    return who.require_group()


@router.put("/api/app/accounts/{account_id}/sharing")
async def set_sharing(account_id: uuid.UUID, body: SharingSettings, who: AppUser) -> SharingSettings:
    """Owner only; bounds from the group's sharing rules and the plan type (quota); applies on the next request."""
    _group(who)
    async with _tx() as s:
        saved = await settings_mod.save(
            s, who.user_id, account_id, body.sharing_enabled, body.limit_pct, body.leftovers_enabled
        )
    return SharingSettings(
        sharing_enabled=saved.sharing_enabled, limit_pct=saved.limit_pct, leftovers_enabled=saved.leftovers_enabled
    )


@router.get("/api/app/gifts")
async def gifts(who: AppUser) -> Gifts:
    _group(who)
    async with _tx() as s:
        return Gifts.model_validate(await views.gifts(s, who.user_id))


@router.delete("/api/app/gifts/{gift_id}", status_code=204)
async def stop_gift(gift_id: uuid.UUID, who: AppUser) -> None:
    _group(who)
    async with _tx() as s:
        if await gifts_mod.stop(s, gift_id, who.user_id, service.get().now_dt()) is None:
            raise Refused(404, "No such gift")


async def _queue(s: AsyncSession, user_id: str, group_id: str, items: list[str]) -> Queue:
    from ...db.models import Gift

    d = service.get()
    since = d.now_dt() - NEW_GIFT
    q = select(Gift.id).where(Gift.receiver_id == user_id, Gift.status != "ended", Gift.approved_at > since)
    new = {str(g) for g in (await s.execute(q)).scalars()}
    extras = await low.queue_extras(s, d.redis, user_id, group_id, int(d.now() * 1000))
    return Queue(
        items=[QueueItem.model_validate(views.queue_item(i, new)) for i in items],
        spare_movable=await queue_mod.spare_movable(s, user_id),
        spare=[SpareAccount.model_validate(x) for x in extras["spare"]],
        low=RunningLow.model_validate(extras["low"]) if extras["low"] else None,
    )


@router.get("/api/app/queue")
async def queue(who: AppUser) -> Queue:
    group = _group(who)
    async with _tx() as s:
        return await _queue(s, who.user_id, group, await queue_mod.ensure(s, who.user_id))


def _item_str(i: QueueItem) -> str:
    if i.kind == "own" and i.account_id:
        return f"own:{i.account_id}"
    if i.kind == "gift" and i.gift_id:
        return f"gift:{i.gift_id}"
    if i.kind == "spare" and not i.account_id and not i.gift_id:
        return rules.SPARE
    raise Refused(400, "Each item needs its account or gift id")


@router.put("/api/app/queue")
async def reorder_queue(body: QueueOrder, who: AppUser) -> Queue:
    group = _group(who)
    async with _tx() as s:
        try:
            items = await queue_mod.reorder(s, who.user_id, [_item_str(i) for i in body.items])
        except rules.Invalid as e:
            raise Refused(400, str(e)) from None
        return await _queue(s, who.user_id, group, items)


@router.get("/api/app/group/accounts")
async def askable_accounts(who: AppUser) -> list[AskableAccount]:
    """'Ask someone in <group>': other people's accounts that can take gifts, then linked ask-only groups'."""
    group = _group(who)
    async with _tx() as s:
        rows = await views.askable(s, who.user_id, group, service.get().now_dt())
    return [AskableAccount.model_validate(r) for r in rows]


@router.get("/api/app/asks")
async def asks(who: AppUser) -> Asks:
    _group(who)
    async with _tx() as s:
        return Asks.model_validate(await views.asks(s, who.user_id, service.get().now_dt()))


async def _ask_out(s: AsyncSession, ask_id: uuid.UUID, incoming: bool) -> AskOut:
    from ...db.models import Account, Ask

    ask = await s.get(Ask, ask_id)
    assert ask is not None
    a = await s.get(Account, ask.account_id)
    assert a is not None
    people = await asks_mod.store.people(s, {ask.asker_id, ask.owner_id})
    return AskOut.model_validate(await views.ask_out(s, ask, a, people, incoming, service.get().now_dt()))


@router.post("/api/app/asks", status_code=201)
async def create_ask(body: AskCreate, who: AppUser) -> AskOut:
    group = _group(who)
    async with _tx() as s:
        ask = await asks_mod.create(
            s, who.user_id, group, body.account_id, body.amount, body.duration, body.message, service.get().now_dt()
        )
        return await _ask_out(s, ask.id, False)


@router.post("/api/app/asks/{ask_id}/answer")
async def answer_ask(ask_id: uuid.UUID, body: AskAnswer, who: AppUser) -> AskAnswered:
    """409 `keyconnect_conflict` when the room left to give changed below the amount."""
    group = _group(who)
    async with _tx() as s:
        ask, g = await asks_mod.answer(
            s, who.user_id, group, ask_id, body.answer == "yes", body.amount, service.get().now_dt()
        )
        out = await _ask_out(s, ask.id, False)
        gift = None
        if g is not None:
            from ...db.models import Account

            a = await s.get(Account, g.account_id)
            assert a is not None
            people = await asks_mod.store.people(s, {g.giver_id, g.receiver_id})
            gift = GiftOut.model_validate(await views.gift_out(s, g, a, people))
        return AskAnswered(ask=out, gift=gift)
