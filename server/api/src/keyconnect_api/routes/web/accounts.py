"""Browser class: read-only list of the accounts the caller may see (own + group). WP-accounts."""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from ...accounts import service, views
from ...auth import WebUser
from ...errors import Code, KeyConnectError
from ..common import AccountStatus, Person, Plan, Window

router = APIRouter()


class AccountSummary(BaseModel):
    id: uuid.UUID
    label: str  # the owner's account name
    provider: str
    provider_name: str  # "Claude"
    family: str
    owner: Person | None  # None: a group account (D24), owned by the group
    managed_by: Person | None = None  # group account: the admin who connected it ("Managed by Ana Kovacs")
    shared_all: bool = False  # a provider shared with all groups (D18): "Shared with all groups", no owner
    plan: Plan
    status: AccountStatus
    sharing_enabled: bool
    limit_pct: int | None
    windows: list[Window]


@router.get("/api/web/accounts")
async def accounts(who: WebUser) -> list[AccountSummary]:
    """The caller's group only (403 without exactly one group)."""
    group_id = who.require_group()
    async with service.get().sessions() as s:
        return [AccountSummary.model_validate(a) for a in await views.group(s, group_id)]


@router.get("/api/web/accounts/{account_id}")
async def account(account_id: uuid.UUID, who: WebUser) -> AccountSummary:
    """404 for an account outside the caller's group (no field of it in the body)."""
    group_id = who.require_group()
    async with service.get().sessions() as s:
        found = await views.group(s, group_id, account_id)
    if not found:
        raise KeyConnectError(404, Code.NOT_FOUND, "Account not found")
    return AccountSummary.model_validate(found[0])
