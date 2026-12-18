"""Joining a group (group-administration "Accepting an invite never leaves a user without a home group", "Joining
through an invite link", D4, D17): by an ask-only invite id, or by a join token (invite link or personal email
link). One `MembershipService.join` call: the use or status check is one statement in the membership transaction.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import Group, Membership, User
from ..errors import Code, KeyConnectError
from ..identity.membership import Actor, MembershipService
from . import invites, links


@dataclass(frozen=True)
class Target:
    kind: str  # link | personal
    group_id: str
    group_name: str
    object_id: uuid.UUID
    inviter: str  # user id of who made the link or invite
    email: str | None = None  # personal links: the invited email


async def target(session: AsyncSession, h: str, now: datetime) -> Target | None:
    """By token hash (the held join of a signed-out visitor keeps only the hash)."""
    found = await links.find(session, h, now)
    if found is not None:
        return Target("link", found.group_id, found.group_name, found.link_id, found.created_by)
    personal = await invites.find_personal(session, h, now)
    if personal is not None:
        inv, name = personal
        return Target("personal", inv.group_id, name, inv.id, inv.inviter_id, inv.invitee_email)
    return None


async def describe(session: AsyncSession, t: Target, user_id: str | None) -> dict[str, Any]:
    """What the join page shows: the group, and for a signed-in user whether they are in it already and (personal
    links) whether their verified email matches."""
    by = await session.get(User, t.inviter)
    out: dict[str, Any] = {
        "group": t.group_name,
        "kind": t.kind,
        "inviter": by.display_name if by else "",
        "signed_in": user_id is not None,
    }
    if user_id is not None:
        out["already_member"] = await session.get(Membership, (user_id, t.group_id)) is not None
        if t.kind == "personal":
            u = await session.get(User, user_id)
            out["email_matches"] = bool(u and u.email and u.email.lower() == t.email)
    return out


async def accept_token(
    svc: MembershipService, sessions: async_sessionmaker[AsyncSession], user_id: str, h: str, now: datetime
) -> dict[str, Any]:
    async with sessions() as session:
        t = await target(session, h, now)
        if t is None:
            raise links.invalid()
        if t.kind == "personal":
            u = await session.get(User, user_id)
            if not (u and u.email and u.email.lower() == t.email):
                raise KeyConnectError(403, Code.FORBIDDEN, invites.OTHER_EMAIL)
    if t.kind == "link":
        tr = await svc.join(
            Actor(user_id, "web"), user_id, t.group_id, links.claim(t.object_id, now), {"invite_link": str(t.object_id)}
        )
    else:
        tr = await svc.join(
            Actor(user_id, "web"), user_id, t.group_id, invites.claim(t.object_id, now), {"invite": str(t.object_id)}
        )
    return {
        "group": {"id": t.group_id, "name": t.group_name},
        "membership": "home" if tr.new.home == t.group_id else "ask_only",
    }


async def accept_invite(
    svc: MembershipService,
    sessions: async_sessionmaker[AsyncSession],
    user_id: str,
    invite_id: uuid.UUID,
    now: datetime,
) -> dict[str, Any]:
    async with sessions() as session:
        inv = await invites.own_pending(session, user_id, invite_id, now)
        g = await session.get(Group, inv.group_id)
        name = g.name if g else ""
    tr = await svc.join(
        Actor(user_id, "web"), user_id, inv.group_id, invites.claim(inv.id, now), {"invite": str(inv.id)}
    )
    return {
        "group": {"id": inv.group_id, "name": name},
        "membership": "home" if tr.new.home == inv.group_id else "ask_only",
    }
