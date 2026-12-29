"""Who may change an account (change group-admins-and-admin-plugin D24; subscription-accounts "Group accounts managed
by admins").

A personal account is its owner's alone: anyone else gets 404, as before. A group account (`owner_id` None) belongs to
its group: that group's admins (`keyconnect-group-admin` of it) and realm admins may connect, sign in again, rename,
pause and disconnect it; anyone else gets 403. Service functions take an `Actor` or a bare user id (an owner).
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, Role, User
from ..errors import Code, KeyConnectError
from ..identity import store as identity_store

NOT_ADMIN = "Only an admin of this group can change its group accounts."
NOT_REALM_ADMIN = "Only a realm admin can change a provider shared with all groups."


@dataclass(frozen=True)
class Actor:
    user_id: str
    is_admin: bool = False  # realm admin (`keyconnect-admin`)
    group_admin_of: str | None = None  # `keyconnect-group-admin` of this (home) group
    source: str = "app"  # audit source: "app", "web (group admin)", "plugin"

    @classmethod
    def of(cls, who: Any, source: str = "app") -> "Actor":
        """From an `auth.Principal` (roles resolved from KeyConnect's records on every request)."""
        return cls(who.user_id, bool(who.is_admin), who.group_admin_of, source)


def actor(who: "Actor | str") -> Actor:
    return who if isinstance(who, Actor) else Actor(who)


def admin_of(who: "Actor | str", group_id: str | None) -> bool:
    a = actor(who)
    return bool(group_id) and (a.is_admin or a.group_admin_of == group_id)


def check_group(who: "Actor | str", group_id: str | None) -> None:
    """Connecting a group account for `group_id`: 403 unless realm admin or that group's admin."""
    if not admin_of(who, group_id):
        raise KeyConnectError(403, Code.FORBIDDEN, NOT_ADMIN)


def check_realm_admin(who: "Actor | str") -> None:
    """A provider shared with all groups (D18): only a realm admin creates, edits, pauses or disconnects it."""
    if not actor(who).is_admin:
        raise KeyConnectError(403, Code.FORBIDDEN, NOT_REALM_ADMIN)


def check_account(who: "Actor | str", a: Account | None, *, gone: tuple[str, ...] = ("disconnected",)) -> Account:
    """The account `who` may change: its owner, or for a group account the group's admins (403); else 404."""
    if a is None or a.status in gone:
        raise KeyConnectError(404, Code.NOT_FOUND, "Account not found")
    if a.shared_all:  # D18: realm admins only
        check_realm_admin(who)
        return a
    if a.owner_id is None:
        check_group(who, a.group_id)
        return a
    if a.owner_id != actor(who).user_id:
        raise KeyConnectError(404, Code.NOT_FOUND, "Account not found")
    return a


async def realm_admins(session: AsyncSession) -> list[str]:
    """The active realm admins: together they keep a provider shared with all groups signed in (D30)."""
    q = select(Role.user_id).join(User, User.id == Role.user_id).where(User.status == "active")
    return list((await session.execute(q.where(Role.role == identity_store.ADMIN).order_by(Role.user_id))).scalars())


async def admins(session: AsyncSession, group_id: str | None) -> list[str]:
    """Who keeps a group account alive: the group's admins, else (none appointed) the active realm admins."""
    q = select(Role.user_id).join(User, User.id == Role.user_id).where(User.status == "active")
    found = list(
        (
            await session.execute(
                q.where(Role.role == identity_store.GROUP_ADMIN, Role.group_id == group_id).order_by(Role.user_id)
            )
        ).scalars()
    )
    if found or not group_id:
        return found
    return await realm_admins(session)
