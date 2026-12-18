"""Owner sharing settings per account (share-requests "Owner sharing settings per account", "Limit cannot
drop below active gifts"; quota "Sharing features per plan type", "Limit bounds"). Applies on the next
request: the account hash's sharing fields are re-mirrored right after the commit."""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account
from . import mirror, rules, store
from .asks import Refused


@dataclass(frozen=True)
class Saved:
    sharing_enabled: bool
    limit_pct: int | None
    leftovers_enabled: bool


async def save(
    session: AsyncSession,
    owner: str,
    account_id: uuid.UUID,
    enabled: bool | None,
    limit_pct: int | None,
    leftovers: bool | None,
) -> Saved:
    """Partial update: None keeps the stored value (each app control saves on its own)."""
    a = await store.lock_account(session, account_id)
    if a is None or a.owner_id != owner or a.status == "disconnected":
        raise Refused(404, "No such account")
    enabled = a.sharing_enabled if enabled is None else enabled
    leftovers = a.leftovers_enabled if leftovers is None else leftovers
    try:
        rules.check_features(a.plan, limit_pct, leftovers)
        if limit_pct is not None:
            await check_limit(session, a, limit_pct)
    except rules.Invalid as e:
        raise Refused(400, str(e)) from None
    a.sharing_enabled, a.leftovers_enabled = enabled, leftovers
    if limit_pct is not None:
        a.limit_pct = limit_pct
    mirror.mark(session, accounts=[a.id])
    return Saved(a.sharing_enabled, a.limit_pct, a.leftovers_enabled)


async def check_limit(session: AsyncSession, a: Account, limit_pct: int) -> None:
    r = await store.group_rules(session, a.group_id)
    given = store.given(await store.live_gifts(session, a.id))
    lo, hi = rules.limit_bounds(r, store.provider_bound(r, a), rules.unit_to_pct(given, a.plan, a.weekly_budget_usd))
    rules.check_limit(limit_pct, lo, hi)
