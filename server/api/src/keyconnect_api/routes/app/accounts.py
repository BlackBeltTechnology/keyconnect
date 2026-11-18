"""Desktop class: own accounts, providers, server-run provider logins, disconnect. WP-accounts.

Login flow (subscription-accounts, D15): `POST /api/app/logins` -> authorize URL + loopback port/path (or a
device code); the app opens the browser, catches the redirect on 127.0.0.1 and ::1 and posts the whole
URL to `/api/app/logins/{id}/redirect`; the server checks state, exchanges the code, stores the tokens.
The app never sees provider tokens.
"""

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...auth import AppUser
from ...errors import not_implemented
from ..common import AccountStatus, Person, Plan, StrictBody, Unit, Window

router = APIRouter()


class Provider(BaseModel):
    id: str
    name: str
    family: str
    login: Literal["browser", "device", "api_key"]
    plan: Plan
    default_fee_usd: Decimal | None
    needs_weekly_budget: bool  # metered and prepaid plans


class GiftGiven(BaseModel):
    gift_id: uuid.UUID
    receiver: Person
    amount: Decimal
    unit: Unit
    window_label: str  # every 5 hours | every day | every week | every month
    ends_at: str | None


class OwnAccount(BaseModel):
    id: uuid.UUID
    label: str
    provider: str
    plan: Plan
    status: AccountStatus
    paused_by: Literal["keyconnect", "admin"] | None  # admin: "Paused by an admin"
    windows: list[Window]
    left_pct: float | None  # 100 - used of the most used window
    sharing_enabled: bool
    limit_pct: int | None
    leftovers_enabled: bool
    limit_min_pct: int | None  # max(10, gifts given rounded up to 5)
    limit_max_pct: int | None  # group highest, or the provider highest when lower
    weekly_budget_usd: int | None
    gifts_given: list[GiftGiven]


class LoginStart(StrictBody):
    provider_id: str
    account_id: uuid.UUID | None = None  # sign in again
    weekly_budget_usd: int | None = Field(default=None, ge=1, le=100_000)
    fee_usd: Decimal | None = Field(default=None, ge=0)


class DeviceCode(BaseModel):
    verification_uri: str
    user_code: str
    interval_s: int
    expires_in_s: int


class LoginStarted(BaseModel):
    login_id: uuid.UUID
    kind: Literal["browser", "device"]
    authorize_url: str | None  # https only
    loopback_port: int | None
    redirect_path: str | None
    device: DeviceCode | None


class LoginStatus(BaseModel):
    login_id: uuid.UUID
    status: Literal["pending", "done", "expired", "denied", "failed", "cancelled"]
    account_id: uuid.UUID | None
    message: str | None  # e.g. "This account can't be connected here"


class LoginRedirect(StrictBody):
    redirect_url: str  # the full loopback URL the browser was sent to


class ApiKeyAccount(StrictBody):
    provider_id: str
    api_key: str
    weekly_budget_usd: int | None = Field(default=None, ge=1, le=100_000)
    fee_usd: Decimal | None = Field(default=None, ge=0)


@router.get("/api/app/providers")
def providers(who: AppUser) -> list[Provider]:
    raise not_implemented()


@router.get("/api/app/accounts")
def accounts(who: AppUser) -> list[OwnAccount]:
    raise not_implemented()


@router.post("/api/app/accounts", status_code=201)
def add_api_key_account(body: ApiKeyAccount, who: AppUser) -> OwnAccount:
    raise not_implemented()


@router.delete("/api/app/accounts/{account_id}", status_code=204)
def disconnect(account_id: uuid.UUID, who: AppUser) -> None:
    """Unroutable at once; gifts end, queues and open asks close; then LiteLLM delete, then credentials."""
    raise not_implemented()


@router.post("/api/app/logins", status_code=201)
def start_login(body: LoginStart, who: AppUser) -> LoginStarted:
    """At most 3 pending logins per user; state bound to user and login, single use, 10 minutes."""
    raise not_implemented()


@router.get("/api/app/logins/{login_id}")
def login_status(login_id: uuid.UUID, who: AppUser) -> LoginStatus:
    raise not_implemented()


@router.post("/api/app/logins/{login_id}/redirect")
def finish_login(login_id: uuid.UUID, body: LoginRedirect, who: AppUser) -> LoginStatus:
    raise not_implemented()


@router.delete("/api/app/logins/{login_id}", status_code=204)
def cancel_login(login_id: uuid.UUID, who: AppUser) -> None:
    raise not_implemented()
