"""Browser class: read-only list of the accounts the caller may see (own + group). WP-accounts."""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from ...auth import WebUser
from ...errors import not_implemented
from ..common import AccountStatus, Person, Plan, Window

router = APIRouter()


class AccountSummary(BaseModel):
    id: uuid.UUID
    label: str
    provider: str
    family: str
    owner: Person
    plan: Plan
    status: AccountStatus
    sharing_enabled: bool
    limit_pct: int | None
    windows: list[Window]


@router.get("/api/web/accounts")
def accounts(who: WebUser) -> list[AccountSummary]:
    """The caller's group only (403 without exactly one group)."""
    raise not_implemented()


@router.get("/api/web/accounts/{account_id}")
def account(account_id: uuid.UUID, who: WebUser) -> AccountSummary:
    """404 for an account outside the caller's group (no field of it in the body)."""
    raise not_implemented()
