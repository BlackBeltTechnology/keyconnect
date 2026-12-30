"""Joining a group through an invite link (group-administration "Joining through an invite link", D17). One
`MembershipService.join` call: the link's use check is one statement in the membership transaction.
"""

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import Membership, User
from ..identity import store
from ..identity.membership import Actor, MembershipService
from . import links


async def describe(session: AsyncSession, link: links.Found, user_id: str | None) -> dict[str, Any]:
    """What the join page shows: the group, who made the link and, for a signed-in user, whether they are in the
    group already and whether they have a home group (someone new joins without a second question)."""
    by = await session.get(User, link.created_by)
    out: dict[str, Any] = {
        "group": link.group_name,
        "inviter": by.display_name if by else "",
        "signed_in": user_id is not None,
    }
    if user_id is not None:
        out["already_member"] = await session.get(Membership, (user_id, link.group_id)) is not None
        out["has_home"] = await store.home_group(session, user_id) is not None
    return out


async def accept(
    svc: MembershipService, sessions: async_sessionmaker[AsyncSession], user_id: str, h: str, now: datetime
) -> dict[str, Any]:
    async with sessions() as session:
        link = await links.find(session, h, now)
    if link is None:
        raise links.invalid()
    claim = links.claim(link.link_id, user_id, now)
    tr = await svc.join(Actor(user_id, "web"), user_id, link.group_id, claim, {"invite_link": str(link.link_id)})
    return {
        "group": {"id": link.group_id, "name": link.group_name},
        "membership": "home" if tr.new.home == link.group_id else "ask_only",
    }
