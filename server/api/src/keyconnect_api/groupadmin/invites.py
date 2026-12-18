"""Group invites (group-administration, D4, D5): an ask-only invite of an existing user found by exact email, or an
email invite with a personal join link for someone without a home group (valid 7 days or the realm's invite link
maximum if shorter). Callers pass their session and commit; the accept itself is `MembershipService.join` with
`claim` from here.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Group, GroupInvite, Membership, Role, User
from ..errors import Code, KeyConnectError
from ..identity import store
from ..identity.membership import Actor
from . import links, tokens

LIFETIME = timedelta(days=7)
AGAIN_AFTER = timedelta(hours=24)
OTHER_EMAIL = "This invite is for another email address"
NOT_FOUND = "This invitation is no longer open"


def _conflict(message: str, **extra: Any) -> KeyConnectError:
    return KeyConnectError(409, Code.CONFLICT, message, extra=extra or None)


def _first(name: str) -> str:
    return name.split(" ")[0] if name else name


def norm_email(email: str) -> str:
    return email.strip().lower()


def status_of(inv: GroupInvite, now: datetime) -> str:
    return "expired" if inv.status == "pending" and inv.expires_at <= now else inv.status


async def _person(session: AsyncSession, email: str) -> tuple[User, str | None] | None:
    """The KeyConnect user with this verified email (users keep only verified emails), preferring one with a home
    group; with their home group id."""
    q = (
        select(User, store.home_of())
        .where(func.lower(User.email) == norm_email(email))
        .order_by(store.home_of().is_(None), User.created_at)
    )
    row = (await session.execute(q)).first()
    return (row[0], row[1]) if row else None


async def _group_name(session: AsyncSession, group_id: str | None) -> str:
    g = await session.get(Group, group_id) if group_id else None
    return g.name if g else ""


async def lookup(session: AsyncSession, group_id: str, email: str, now: datetime) -> dict[str, Any]:
    """What "Add person" will do for this email: `new` (email invite) or `existing` (ask-only invite of a person
    with another home group). Refuses people already in the group or already invited."""
    group = await _group_name(session, group_id)
    found = await _person(session, email)
    if found is None or found[1] is None:
        await _no_open_email_invite(session, group_id, email, now)
        return {"kind": "new", "email": norm_email(email)}
    u, home = found
    await _invitable(session, group_id, group, u, now)
    return {
        "kind": "existing",
        "email": norm_email(email),
        "person": {"user_id": u.id, "name": u.display_name, "home_group": await _group_name(session, home)},
    }


async def _no_open_email_invite(session: AsyncSession, group_id: str, email: str, now: datetime) -> None:
    q = select(GroupInvite).where(
        GroupInvite.group_id == group_id,
        func.lower(GroupInvite.invitee_email) == norm_email(email),
        GroupInvite.status == "pending",
        GroupInvite.expires_at > now,
    )
    if (await session.execute(q)).first() is not None:
        raise _conflict(f"{norm_email(email)} is already invited")


async def _invitable(session: AsyncSession, group_id: str, group: str, u: User, now: datetime) -> None:
    if await session.get(Membership, (u.id, group_id)) is not None:
        raise _conflict(f"Already in {group}")
    q = (
        select(GroupInvite)
        .where(GroupInvite.group_id == group_id, GroupInvite.invitee_user_id == u.id)
        .order_by(GroupInvite.created_at.desc())
        .limit(1)
    )
    last = (await session.execute(q)).scalar_one_or_none()
    if last is None:
        return
    state = status_of(last, now)
    if state == "pending":
        raise _conflict(f"{u.display_name} is already invited")
    ended = last.expires_at if state == "expired" else last.answered_at
    if state in ("declined", "expired") and ended is not None and now - ended < AGAIN_AFTER:
        raise _conflict(f"You can invite {_first(u.display_name)} again 24 hours after the last invitation ended")


async def _expire_stale(session: AsyncSession, group_id: str, now: datetime) -> None:
    """Pending past their expiry are stored as expired before a new invite (the one-pending index)."""
    await session.execute(
        update(GroupInvite)
        .where(GroupInvite.group_id == group_id, GroupInvite.status == "pending", GroupInvite.expires_at <= now)
        .values(status="expired", answered_at=GroupInvite.expires_at)
    )


async def invite_existing(session: AsyncSession, actor: Actor, group_id: str, email: str, now: datetime) -> GroupInvite:
    """Ask-only invite of an existing user with another home group, found by exact (verified) email."""
    group = await _group_name(session, group_id)
    found = await _person(session, email)
    if found is None or found[1] is None:
        raise KeyConnectError(404, Code.NOT_FOUND, "Nobody in KeyConnect uses this email. Add them by email instead.")
    u, _ = found
    await _invitable(session, group_id, group, u, now)
    await _expire_stale(session, group_id, now)
    inv = GroupInvite(
        id=uuid.uuid4(),
        group_id=group_id,
        invitee_user_id=u.id,
        inviter_id=actor.user_id,
        status="pending",
        created_at=now,
        expires_at=now + LIFETIME,
    )
    session.add(inv)
    audit.record(
        session,
        actor=actor.user_id,
        action="invite.create",
        source=actor.source,
        object_type="invite",
        object_id=str(inv.id),
        group_id=group_id,
        before={"membership": "none"},
        after={"person": u.display_name, "membership": "ask-only, pending"},
    )
    return inv


async def invite_email(
    session: AsyncSession, actor: Actor, group_id: str, email: str, now: datetime, origin: str
) -> tuple[GroupInvite, str]:
    """Email invite with a personal join link for the admin's group as home group (D5). A person who already has a
    home group is offered an ask-only invite instead (409 `offer`); returns the invite and the link (shown once)."""
    email = norm_email(email)
    found = await _person(session, email)
    group = await _group_name(session, group_id)
    if found is not None and found[1] is not None:
        u, home = found
        if home == group_id or await session.get(Membership, (u.id, group_id)) is not None:
            raise _conflict(f"Already in {group}")
        raise _conflict(
            f"{u.display_name} already uses KeyConnect. Invite {_first(u.display_name)} as an ask-only member.",
            offer="ask_only",
            person={"user_id": u.id, "name": u.display_name, "home_group": await _group_name(session, home)},
        )
    await _no_open_email_invite(session, group_id, email, now)
    await _expire_stale(session, group_id, now)
    max_days = await links.get_max_days(session)
    token = tokens.new_token()
    inv = GroupInvite(
        id=uuid.uuid4(),
        group_id=group_id,
        invitee_email=email,
        inviter_id=actor.user_id,
        status="pending",
        token_hash=tokens.token_hash(token),
        created_at=now,
        expires_at=now + min(LIFETIME, timedelta(days=max_days)),
    )
    session.add(inv)
    audit.record(
        session,
        actor=actor.user_id,
        action="invite.email",
        source=actor.source,
        object_type="invite",
        object_id=str(inv.id),
        group_id=group_id,
        after={"email": email, "membership": "home, pending"},
    )
    return inv, tokens.join_url(origin, token)


async def withdraw(session: AsyncSession, actor: Actor, group_id: str, invite_id: uuid.UUID, now: datetime) -> None:
    inv = await session.get(GroupInvite, invite_id, with_for_update=True)
    if inv is None or inv.group_id != group_id or status_of(inv, now) != "pending":
        raise KeyConnectError(404, Code.NOT_FOUND, NOT_FOUND)
    inv.status, inv.answered_at = "withdrawn", now
    audit.record(
        session,
        actor=actor.user_id,
        action="invite.withdraw",
        source=actor.source,
        object_type="invite",
        object_id=str(inv.id),
        group_id=group_id,
        before={"status": "pending"},
        after={"status": "withdrawn"},
    )


async def list_for_group(session: AsyncSession, group_id: str, now: datetime) -> list[dict[str, Any]]:
    """The group's invites except accepted ones, newest first, in words (no ids beyond the row id)."""
    inviter = User.__table__.alias("inviter")
    q = (
        select(GroupInvite, User.display_name, store.home_of(GroupInvite.invitee_user_id), inviter.c.display_name)
        .join(User, User.id == GroupInvite.invitee_user_id, isouter=True)
        .join(inviter, inviter.c.id == GroupInvite.inviter_id, isouter=True)
        .where(GroupInvite.group_id == group_id, GroupInvite.status != "accepted")
        .order_by(GroupInvite.created_at.desc())
    )
    admins = set(
        (
            await session.execute(select(Role.user_id).where((Role.group_id == group_id) | (Role.role == store.ADMIN)))
        ).scalars()
    )
    homes: dict[str, str] = {}
    out = []
    for inv, name, home, by in (await session.execute(q)).all():
        if home and home not in homes:
            homes[home] = await _group_name(session, home)
        state = status_of(inv, now)
        ended = inv.expires_at if state == "expired" else inv.answered_at
        out.append(
            {
                "id": inv.id,
                "kind": "ask_only" if inv.invitee_user_id else "email",
                "person": name or inv.invitee_email or "",
                "home_group": homes.get(home) if home else None,
                "status": state,
                "sent_at": inv.created_at.isoformat(),
                "expires_at": inv.expires_at.isoformat(),
                "invite_again_at": (ended + AGAIN_AFTER).isoformat()
                if state in ("declined", "expired") and ended
                else None,
                "made_by": {"user_id": inv.inviter_id, "name": by or "", "former": inv.inviter_id not in admins},
            }
        )
    return out


async def pending_for_user(session: AsyncSession, user_id: str, now: datetime) -> list[dict[str, Any]]:
    """The invitation cards of a user: open ask-only invites, oldest first."""
    q = (
        select(GroupInvite, Group.name, User.display_name)
        .join(Group, Group.id == GroupInvite.group_id)
        .join(User, User.id == GroupInvite.inviter_id, isouter=True)
        .where(
            GroupInvite.invitee_user_id == user_id,
            GroupInvite.status == "pending",
            GroupInvite.expires_at > now,
            Group.deleted_at.is_(None),
        )
        .order_by(GroupInvite.created_at)
    )
    home = await _group_name(session, await store.home_group(session, user_id))
    return [
        {
            "id": inv.id,
            "group": {"id": inv.group_id, "name": gname},
            "inviter": by or "",
            "home_group": home or None,
            "expires_at": inv.expires_at.isoformat(),
        }
        for inv, gname, by in (await session.execute(q)).all()
    ]


async def own_pending(session: AsyncSession, user_id: str, invite_id: uuid.UUID, now: datetime) -> GroupInvite:
    inv = await session.get(GroupInvite, invite_id)
    if inv is None or inv.invitee_user_id != user_id or status_of(inv, now) != "pending":
        raise KeyConnectError(404, Code.NOT_FOUND, NOT_FOUND)
    return inv


async def decline(session: AsyncSession, user_id: str, invite_id: uuid.UUID, now: datetime) -> None:
    inv = await own_pending(session, user_id, invite_id, now)
    inv.status, inv.answered_at = "declined", now
    audit.record(
        session,
        actor=user_id,
        action="invite.decline",
        source="web",
        object_type="invite",
        object_id=str(inv.id),
        group_id=inv.group_id,
        before={"status": "pending"},
        after={"status": "declined"},
    )


def claim(invite_id: uuid.UUID, now: datetime):  # type: ignore[no-untyped-def]
    """Accept check in the membership transaction: still pending and not expired, marked accepted atomically."""

    async def run(session: AsyncSession) -> None:
        q = (
            update(GroupInvite)
            .where(GroupInvite.id == invite_id, GroupInvite.status == "pending", GroupInvite.expires_at > now)
            .values(status="accepted", answered_at=now)
            .returning(GroupInvite.id)
        )
        if (await session.execute(q)).first() is None:
            raise KeyConnectError(404, Code.NOT_FOUND, NOT_FOUND)

    return run


async def find_personal(session: AsyncSession, h: str, now: datetime) -> tuple[GroupInvite, str] | None:
    """A usable personal join link by token hash, with its group name."""
    q = (
        select(GroupInvite, Group.name)
        .join(Group, Group.id == GroupInvite.group_id)
        .where(GroupInvite.token_hash == h, Group.deleted_at.is_(None))
    )
    row = (await session.execute(q)).first()
    if row is None or status_of(row[0], now) != "pending":
        return None
    return row[0], row[1]
