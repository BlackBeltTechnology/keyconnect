"""Membership store (identity): Postgres mirror of Keycloak users, groups and memberships.

Group and admin role are ALWAYS resolved from here (never from token claims). `apply_user` writes one
user's current Keycloak state and returns the `Transition` the caller turns into effects (keys, sharing,
accounts, mirror). `resolve(user_id)` is the frozen lookup used by `auth.py`.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ..db import async_url
from ..db.models import Group, GroupSharingRules, Membership, User
from . import rules as sharing_rules
from .groups import GroupState, derive_state
from .keycloak import GroupSnap, UserSnap

_state: dict[str, async_sessionmaker[AsyncSession] | None] = {"sessions": None}


def configure(sessions: async_sessionmaker[AsyncSession] | None) -> None:
    _state["sessions"] = sessions


def sessions() -> async_sessionmaker[AsyncSession]:
    """Process-wide session factory (from KEYCONNECT_DATABASE_URL unless `configure`d)."""
    made = _state["sessions"]
    if made is None:
        from .. import settings

        url = settings.load().require("database_url")
        made = async_sessionmaker(create_async_engine(async_url(url), pool_pre_ping=True), expire_on_commit=False)
        _state["sessions"] = made
    return made


def now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Resolved:
    """Principal fields from the store (docs/architecture.md: `identity.store.resolve`)."""

    user_id: str
    group_id: str | None
    group_state: GroupState
    is_admin: bool
    enabled: bool


@dataclass(frozen=True)
class Transition:
    user_id: str
    old_state: GroupState
    old_group: str | None
    new_state: GroupState
    new_group: str | None
    old_enabled: bool
    new_enabled: bool
    old_admin: bool
    new_admin: bool
    created: bool = False
    old_ask: frozenset[str] = frozenset()  # ask-only groups before
    new_ask: frozenset[str] = frozenset()

    @property
    def lost_ask(self) -> list[str]:
        """Ask-only groups the user no longer has while keeping the same home group."""
        if not (self.was_active and self.active and self.old_group == self.new_group):
            return []
        return sorted(self.old_ask - self.new_ask)

    @property
    def active(self) -> bool:
        """Exactly one group and enabled: may hold active keys and accounts."""
        return self.new_enabled and self.new_state == "one"

    @property
    def was_active(self) -> bool:
        return self.old_enabled and self.old_state == "one"

    @property
    def changed(self) -> bool:
        return (self.old_state, self.old_group, self.old_enabled, self.old_admin, self.old_ask) != (
            self.new_state,
            self.new_group,
            self.new_enabled,
            self.new_admin,
            self.new_ask,
        )

    @property
    def group_changed(self) -> bool:
        return (self.old_state, self.old_group) != (self.new_state, self.new_group)


async def resolve(user_id: str, session: AsyncSession | None = None) -> Resolved | None:
    """The caller's group and role from the store; None if the user is unknown (not synced yet)."""
    if session is None:
        async with sessions()() as s:
            return await resolve(user_id, s)
    u = await session.get(User, user_id)
    if u is None:
        return None
    return Resolved(
        u.id,
        u.group_id if u.group_state == "one" else None,
        cast(GroupState, u.group_state),
        u.is_admin,
        u.enabled,
    )


async def ask_groups(session: AsyncSession, user_id: str) -> set[str]:
    """The user's ask-only groups: their other direct groups while they have one home group (state "one")."""
    u = await session.get(User, user_id)
    if u is None or u.group_state != "one" or not u.enabled:
        return set()
    rows = await session.execute(select(Membership.group_id).where(Membership.user_id == user_id))
    return {g for g in rows.scalars() if g != u.group_id}


async def apply_group(session: AsyncSession, g: GroupSnap) -> tuple[Group, bool]:
    """Upsert one group by Keycloak id (rename keeps everything). Returns (row, renamed)."""
    row = await session.get(Group, g.id)
    if row is None:
        row = Group(id=g.id, name=g.name, path=g.path, parent_id=g.parent_id)
        session.add(row)
        await session.flush()
        return row, False
    renamed = row.name != g.name or row.deleted_at is not None
    row.name, row.path, row.parent_id, row.deleted_at, row.synced_at = g.name, g.path, g.parent_id, None, now()
    return row, renamed


async def apply_rules(session: AsyncSession, group_id: str, raw: str | None) -> sharing_rules.Parsed:
    """Validate `keyconnect.sharing`; store it only if valid (else keep the last valid rules)."""
    row = await session.get(GroupSharingRules, group_id)
    if row is not None and row.raw == raw:
        return sharing_rules.Parsed(row.rules)
    parsed = sharing_rules.parse(raw, row.rules if row and row.valid else None)
    if row is None:
        session.add(GroupSharingRules(group_id=group_id, rules=parsed.rules, raw=raw, valid=parsed.error is None))
    else:
        row.raw, row.updated_at = raw, now()
        if parsed.error is None:
            row.rules, row.valid = parsed.rules, True
    return parsed


async def mark_groups_deleted(session: AsyncSession, keep_ids: set[str]) -> list[str]:
    """Full sync: groups no longer in Keycloak get `deleted_at`. Returns the newly deleted ids."""
    rows = (await session.execute(select(Group).where(Group.deleted_at.is_(None)))).scalars().all()
    gone = [g for g in rows if g.id not in keep_ids]
    for g in gone:
        g.deleted_at = now()
    return [g.id for g in gone]


async def apply_user(session: AsyncSession, user_id: str, snap: UserSnap | None) -> Transition:
    """Write one user's current Keycloak state. `snap` None = deleted in Keycloak (disabled, no groups)."""
    row = await session.get(User, user_id)
    created = row is None
    old = ("none", None, True, False) if row is None else (row.group_state, row.group_id, row.enabled, row.is_admin)
    old_ask = frozenset(await ask_groups(session, user_id))
    paths = snap.group_paths if snap else {}
    for gid, path in paths.items():  # an event can name a group the group sync has not seen yet
        if await session.get(Group, gid) is None:
            name = path.rstrip("/").rsplit("/", 1)[-1]
            session.add(Group(id=gid, name=name, path=path, parent_id=None))
    state, group_id = derive_state(paths, snap.home_group if snap else None)
    enabled = bool(snap and snap.enabled)
    is_admin = bool(snap and snap.is_admin)
    if row is None:
        row = User(id=user_id, username=snap.username if snap else user_id, display_name=user_id)
        session.add(row)
    if snap:
        row.username, row.email, row.display_name = snap.username, snap.email, snap.display_name
    if row.enabled and not enabled:
        row.disabled_at = now()
    if is_admin and not row.is_admin:
        row.admin_granted_at = now()
    if not is_admin:
        row.admin_granted_at = None
    row.enabled, row.is_admin, row.group_state, row.group_id, row.synced_at = (
        enabled,
        is_admin,
        state,
        group_id,
        now(),
    )
    await session.flush()
    await session.execute(delete(Membership).where(Membership.user_id == user_id))
    for gid in paths:
        session.add(Membership(user_id=user_id, group_id=gid))
    await session.flush()
    new_ask = frozenset(await ask_groups(session, user_id))
    return Transition(
        user_id,
        cast(GroupState, old[0]),
        old[1],
        state,
        group_id,
        old[2],
        enabled,
        old[3],
        is_admin,
        created,
        old_ask,
        new_ask,
    )
