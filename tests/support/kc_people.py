"""Seed KeyConnect membership records in L1 tests (keyconnect-owns-membership): a person with a home group,
ask-only groups, roles and a status, written straight to the tables (no effects). Use the membership service
(`identity.membership.MembershipService`) when the test is about a change and its effects."""

from datetime import datetime
from typing import Any

from keyconnect_api.db.models import Membership, Role, User


async def person(
    session: Any,
    uid: str,
    home: str | None = None,
    *,
    ask: tuple[str, ...] = (),
    admin: bool = False,
    group_admin: bool = False,
    granted_at: datetime | None = None,
    status: str = "active",
    suspended_at: datetime | None = None,
    **fields: Any,
) -> User:
    """Adds the rows to an `AsyncSession` (the user flushed first: no relationships order the inserts); the caller
    commits."""
    fields.setdefault("username", uid)
    fields.setdefault("display_name", uid.title())
    fields.setdefault("email_verified", bool(fields.get("email")))
    u = User(id=uid, status=status, suspended_at=suspended_at, **fields)
    session.add(u)
    await session.flush()
    if home:
        session.add(Membership(user_id=uid, group_id=home, kind="home"))
    for g in ask:
        session.add(Membership(user_id=uid, group_id=g, kind="ask_only"))
    if admin:
        extra = {"granted_at": granted_at} if granted_at else {}
        session.add(Role(user_id=uid, role="keyconnect-admin", granted_by="test", **extra))
    if group_admin:
        session.add(Role(user_id=uid, role="keyconnect-group-admin", group_id=home, granted_by="test"))
    return u
