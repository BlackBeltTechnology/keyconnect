"""Reads shared by the sharing modules: rules, gifts given, account locks, windows, people."""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts import definitions
from ..accounts import store as account_store
from ..accounts.naming import shown as _shown
from ..db.models import Account, Gift, Membership, QuotaSnapshot, User
from ..identity import store as identity_store
from . import rules

LIVE_GIFT = ("active", "paused")


async def group_rules(session: AsyncSession, group_id: str | None) -> dict[str, Any]:
    return await account_store.group_rules(session, group_id)


def provider_bound(r: dict[str, Any], a: Account) -> int | None:
    return account_store.provider_highest(r, a.provider_id, a.family)


async def lock_account(session: AsyncSession, account_id: uuid.UUID) -> Account | None:
    return await account_store.load(session, account_id, lock=True)


async def live_gifts(session: AsyncSession, account_id: uuid.UUID) -> list[Gift]:
    q = (
        select(Gift)
        .where(Gift.account_id == account_id, Gift.status.in_(LIVE_GIFT))
        .order_by(Gift.approved_at, Gift.id)
    )
    return list((await session.execute(q)).scalars())


def given(gifts: list[Gift]) -> Decimal:
    return sum((g.amount for g in gifts), Decimal(0))


async def room(session: AsyncSession, a: Account, r: dict[str, Any] | None = None) -> Decimal:
    r = r or await group_rules(session, a.group_id)
    return rules.room(r, a.plan, a.weekly_budget_usd, a.limit_pct, given(await live_gifts(session, a.id)))


async def windows(session: AsyncSession, account_id: uuid.UUID) -> list[str]:
    q = select(QuotaSnapshot.window).where(QuotaSnapshot.account_id == account_id)
    return list((await session.execute(q)).scalars())


async def label(session: AsyncSession, a: Account) -> str:
    return rules.window_label(await windows(session, a.id), a.plan)


async def provider_name(session: AsyncSession, a: Account) -> str:
    d = await definitions.active(session, a.provider_id)
    return d.name if d is not None else a.provider_id


async def shown(session: AsyncSession, a: Account) -> str:
    """The account name in sentences: "Claude 2", or a chosen name with its provider ("'Work' (Claude)")."""
    return _shown(a.label, await provider_name(session, a))


async def people(session: AsyncSession, ids: set[str]) -> dict[str, dict[str, str]]:
    if not ids:
        return {}
    rows = (await session.execute(select(User.id, User.display_name, User.username).where(User.id.in_(ids)))).all()
    return {uid: {"user_id": uid, "name": name or username} for uid, name, username in rows}


async def name(session: AsyncSession, user_id: str) -> str:
    return (await people(session, {user_id})).get(user_id, {"name": user_id})["name"]


async def group_of(session: AsyncSession, user_id: str) -> str | None:
    """The user's home group when active, else None (membership records)."""
    u = await session.get(User, user_id)
    if u is None or u.status != "active":
        return None
    return await identity_store.home_group(session, user_id)


async def ask_groups(session: AsyncSession, user_id: str) -> set[str]:
    """The user's ask-only groups (identity "Home group and ask-only groups") while they are active with a home
    group."""
    return await identity_store.ask_groups(session, user_id)


async def linked(session: AsyncSession, a: str, b: str) -> bool:
    """Two people of different home groups may ask each other and give gifts: one's home group is an ask-only
    group of the other. Never a path to each other's spare tokens."""
    ha, hb = await group_of(session, a), await group_of(session, b)
    if ha is None or hb is None or ha == hb:
        return False
    return hb in await ask_groups(session, a) or ha in await ask_groups(session, b)


async def linked_people(session: AsyncSession, user_id: str, home: str) -> list[str]:
    """Everyone the user is linked with across groups (see `linked`)."""
    mine = await ask_groups(session, user_id)
    members_of_home = select(Membership.user_id).where(Membership.group_id == home, Membership.kind == "ask_only")
    their_home = identity_store.home_of()
    q = select(User.id).where(
        User.status == "active",
        their_home.is_not(None),
        their_home != home,
        their_home.in_(mine) | User.id.in_(members_of_home),
    )
    return sorted((await session.execute(q)).scalars())
