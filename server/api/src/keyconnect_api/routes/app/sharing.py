"""Desktop class: sharing settings, gifts, queue, asks and answers (share-requests). WP-sharing.

Everything is checked inside the caller's group from the membership store; approvals are checked and
recorded in one transaction; amounts are percent (step 5) or USD per rolling 7 days (step $5).
"""

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...auth import AppUser
from ...errors import not_implemented
from ..common import Duration, Person, StrictBody, Unit

router = APIRouter()


class SharingSettings(StrictBody):
    sharing_enabled: bool  # "Let my group use it"
    limit_pct: int | None = Field(default=None, ge=10, le=100, multiple_of=5)  # "Don't let others go over"
    leftovers_enabled: bool = False  # "Give away what I won't use" (percent plans only)


class GiftOut(BaseModel):
    gift_id: uuid.UUID
    account_id: uuid.UUID
    account_label: str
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


class Queue(BaseModel):
    items: list[QueueItem]  # `spare` always last


class QueueOrder(StrictBody):
    items: list[QueueItem]  # exact permutation of the current queue, spare last; else 400


class AskableAccount(BaseModel):
    account_id: uuid.UUID
    label: str
    owner: Person
    unit: Unit
    window_label: str
    max_amount: Decimal  # biggest gift (percent or USD)
    can_ask: bool
    reason: str | None  # "Asked for N%", "Paused by an admin", "Not available right now", ...


class AskCreate(StrictBody):
    account_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    duration: Duration = "1w"
    message: str | None = None  # plain text, at most 200 characters after cleaning (else 400)


class AskOut(BaseModel):
    ask_id: uuid.UUID
    account_id: uuid.UUID
    account_label: str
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


@router.put("/api/app/accounts/{account_id}/sharing")
def set_sharing(account_id: uuid.UUID, body: SharingSettings, who: AppUser) -> SharingSettings:
    """Owner only; bounds from the group's sharing rules and the plan type (quota); applies on the next request."""
    raise not_implemented()


@router.get("/api/app/gifts")
def gifts(who: AppUser) -> Gifts:
    raise not_implemented()


@router.delete("/api/app/gifts/{gift_id}", status_code=204)
def stop_gift(gift_id: uuid.UUID, who: AppUser) -> None:
    raise not_implemented()


@router.get("/api/app/queue")
def queue(who: AppUser) -> Queue:
    raise not_implemented()


@router.put("/api/app/queue")
def reorder_queue(body: QueueOrder, who: AppUser) -> Queue:
    raise not_implemented()


@router.get("/api/app/group/accounts")
def askable_accounts(who: AppUser) -> list[AskableAccount]:
    """'Ask someone in <group>': other people's accounts that are shared or can take gifts."""
    raise not_implemented()


@router.get("/api/app/asks")
def asks(who: AppUser) -> Asks:
    raise not_implemented()


@router.post("/api/app/asks", status_code=201)
def create_ask(body: AskCreate, who: AppUser) -> AskOut:
    raise not_implemented()


@router.post("/api/app/asks/{ask_id}/answer")
def answer_ask(ask_id: uuid.UUID, body: AskAnswer, who: AppUser) -> AskAnswered:
    """409 `keyconnect_conflict` when the room left to give changed below the amount."""
    raise not_implemented()
