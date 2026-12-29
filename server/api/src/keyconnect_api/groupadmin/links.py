"""Invite links (group-administration "Group admin creates invite links", D17) and the realm-wide maximum lifetime
(admin-plugin "Invite link maximum").

Callers pass their own session and commit; every function checks only what it is given (the caller checked the
scope: a group admin for their home group, a realm admin for any group). Used by `/api/web/invite-links/*` and by
the KeyConnect plugin. Tokens are returned once by `create_link` and never stored or logged; the audit names the
link id.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Group, InviteLink, Role, Setting, User
from ..errors import Code, KeyConnectError
from ..identity import store
from ..identity.membership import Actor
from . import tokens

LIFETIMES: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "1d": timedelta(days=1),
    "7d": timedelta(days=7),
    "14d": timedelta(days=14),
    "30d": timedelta(days=30),
}
USES = (1, 5, 10, 25, 50)  # or None: no limit
MAX_DAYS = (1, 7, 14, 30)
DEFAULT_MAX_DAYS = 7
SETTING = "invite_links.max_days"
MAX_LIVE = 20
KEEP_EXPIRED = timedelta(days=30)
INVALID = "This invite link is invalid or has expired"


def _unprocessable(message: str) -> KeyConnectError:
    return KeyConnectError(422, Code.BAD_REQUEST, message)


def invalid() -> KeyConnectError:
    """Every invalid link state answers the same (unknown, revoked, expired, used up)."""
    return KeyConnectError(404, Code.NOT_FOUND, INVALID)


# ------------------------------------------------------------------ the realm maximum
async def get_max_days(session: AsyncSession) -> int:
    row = await session.get(Setting, SETTING)
    days = (row.value or {}).get("days") if row is not None else None
    return days if days in MAX_DAYS else DEFAULT_MAX_DAYS


def lifetimes_allowed(max_days: int) -> list[str]:
    """The "Expires after" choices under the maximum (the same for realm and group admins)."""
    return [k for k, v in LIFETIMES.items() if v <= timedelta(days=max_days)]


async def set_max_days(session: AsyncSession, actor: Actor, days: int) -> int:
    """Realm admin only (the caller checks). Saved at once and audited; live links keep their expiry."""
    if days not in MAX_DAYS:
        raise _unprocessable("Choose 1, 7, 14 or 30 days")
    before = await get_max_days(session)
    if before == days:
        return days
    row = await session.get(Setting, SETTING)
    if row is None:
        session.add(Setting(key=SETTING, value={"days": days}))
    else:
        row.value, row.updated_at = {"days": days}, store.now()
    audit.record(
        session,
        actor=actor.user_id,
        action="invite_links.max_days",
        source=actor.source,
        object_type="settings",
        object_id=SETTING,
        before={"days": before},
        after={"days": days},
    )
    return days


# ------------------------------------------------------------------ links
def status_of(link: InviteLink, now: datetime) -> str:
    if link.revoked_at is not None:
        return "revoked"
    if link.expires_at <= now:
        return "expired"
    if link.max_uses is not None and link.uses >= link.max_uses:
        return "used_up"
    return "live"


async def _admins_of(session: AsyncSession, group_id: str) -> set[str]:
    """People who may make links for the group now: its group admins and the realm admins."""
    q = select(Role.user_id).where((Role.group_id == group_id) | (Role.role == store.ADMIN))
    return set((await session.execute(q)).scalars())


async def list_links(session: AsyncSession, group_id: str, now: datetime) -> list[dict[str, Any]]:
    """A group's links, newest first, with creator ("former" when they lost the right), expiry, uses, status and
    who used a one-person link."""
    joined = User.__table__.alias("joined")
    q = (
        select(InviteLink, User.display_name, joined.c.display_name)
        .join(User, User.id == InviteLink.created_by, isouter=True)
        .join(joined, joined.c.id == InviteLink.used_by, isouter=True)
        .where(InviteLink.group_id == group_id)
        .order_by(InviteLink.created_at.desc())
    )
    admins = await _admins_of(session, group_id)
    return [
        {
            "id": link.id,
            "made_by": {"user_id": link.created_by, "name": name or "", "former": link.created_by not in admins},
            "created_at": link.created_at.isoformat(),
            "expires_at": link.expires_at.isoformat(),
            "max_uses": link.max_uses,
            "uses": link.uses,
            "status": status_of(link, now),
            "used_by": used_by,
        }
        for link, name, used_by in (await session.execute(q)).all()
    ]


async def create_link(
    session: AsyncSession,
    actor: Actor,
    group_id: str,
    lifetime: str,
    max_uses: int | None,
    now: datetime,
    origin: str,
) -> tuple[InviteLink, str]:
    """A new link for a live group; returns the row and its URL (`<origin>/join/<token>`, shown once)."""
    if lifetime not in LIFETIMES:
        raise _unprocessable("Choose 1 hour, 1 day, 7, 14 or 30 days")
    max_days = await get_max_days(session)
    if lifetime not in lifetimes_allowed(max_days):
        raise _unprocessable(
            f"Your admin allows invite links of at most {max_days} {'day' if max_days == 1 else 'days'}"
        )
    if max_uses is not None and max_uses not in USES:
        raise _unprocessable("Choose 1, 5, 10, 25 or 50 people, or no limit")
    await cleanup(session, now)  # links 30 days past expiry go whenever a new one is made (an indexed delete)
    group = await session.get(Group, group_id, with_for_update=True)
    if group is None or group.deleted_at is not None:
        raise KeyConnectError(404, Code.NOT_FOUND, "Group not found")
    live = await session.scalar(
        select(func.count())
        .select_from(InviteLink)
        .where(
            InviteLink.group_id == group_id,
            InviteLink.revoked_at.is_(None),
            InviteLink.expires_at > now,
            (InviteLink.max_uses.is_(None)) | (InviteLink.uses < InviteLink.max_uses),
        )
    )
    if int(live or 0) >= MAX_LIVE:
        raise KeyConnectError(
            409, Code.CONFLICT, f"A group has at most {MAX_LIVE} live invite links. Revoke one first."
        )
    token = tokens.new_token()
    link = InviteLink(
        id=uuid.uuid4(),
        group_id=group_id,
        token_hash=tokens.token_hash(token),
        created_by=actor.user_id,
        created_at=now,
        expires_at=now + LIFETIMES[lifetime],
        max_uses=max_uses,
        uses=0,
    )
    session.add(link)
    audit.record(
        session,
        actor=actor.user_id,
        action="invite_link.create",
        source=actor.source,
        object_type="invite_link",
        object_id=str(link.id),
        group_id=group_id,
        after={"expires_at": link.expires_at.isoformat(), "max_uses": max_uses},
    )
    return link, tokens.join_url(origin, token)


async def get_link(session: AsyncSession, link_id: uuid.UUID) -> InviteLink | None:
    return await session.get(InviteLink, link_id)


async def revoke_link(session: AsyncSession, actor: Actor, link: InviteLink, now: datetime) -> None:
    """Stops the link at once (the accept's atomic check reads `revoked_at`); a second revoke changes nothing."""
    if link.revoked_at is not None:
        return
    link.revoked_at, link.revoked_by = now, actor.user_id
    audit.record(
        session,
        actor=actor.user_id,
        action="invite_link.revoke",
        source=actor.source,
        object_type="invite_link",
        object_id=str(link.id),
        group_id=link.group_id,
        before={"status": "live"},
        after={"status": "revoked"},
    )


# ------------------------------------------------------------------ join side
@dataclass(frozen=True)
class Found:
    link_id: uuid.UUID
    group_id: str
    group_name: str
    created_by: str


async def find(session: AsyncSession, h: str, now: datetime) -> Found | None:
    """A usable link by token hash (None for every invalid state)."""
    q = (
        select(InviteLink, Group.name)
        .join(Group, Group.id == InviteLink.group_id)
        .where(InviteLink.token_hash == h, Group.deleted_at.is_(None))
    )
    row = (await session.execute(q)).first()
    if row is None or status_of(row[0], now) != "live":
        return None
    return Found(row[0].id, row[0].group_id, row[1], row[0].created_by)


def claim(link_id: uuid.UUID, user_id: str, now: datetime):  # type: ignore[no-untyped-def]
    """The accept's use check (D17): one statement in the membership transaction; raises `invalid()` when the link
    was revoked, expired or used up in between (two accepts on the last slot: one wins)."""

    async def run(session: AsyncSession) -> None:
        q = (
            update(InviteLink)
            .where(
                InviteLink.id == link_id,
                InviteLink.revoked_at.is_(None),
                InviteLink.expires_at > now,
                (InviteLink.max_uses.is_(None)) | (InviteLink.uses < InviteLink.max_uses),
            )
            .values(uses=InviteLink.uses + 1, used_by=case((InviteLink.max_uses == 1, user_id)))
            .returning(InviteLink.id)
        )
        if (await session.execute(q)).first() is None:
            raise invalid()

    return run


async def cleanup(session: AsyncSession, now: datetime) -> int:
    """Expired links are deleted 30 days after expiry."""
    res = await session.execute(delete(InviteLink).where(InviteLink.expires_at < now - KEEP_EXPIRED))
    return int(res.rowcount or 0)  # type: ignore[attr-defined]
