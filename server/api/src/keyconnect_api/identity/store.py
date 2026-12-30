"""Membership records (membership, identity): KeyConnect's own users, groups, memberships and roles.

Group, status and roles are ALWAYS resolved from here (never from token claims or Keycloak). `snapshot` reads one
user's authorization state; the membership service (`membership.py`) compares two snapshots as a `Transition` and
turns it into effects (keys, sharing, accounts, mirror). `resolve(user_id)` is the frozen lookup used by `auth.py`.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from ..db import async_engine
from ..db.models import Membership, Role, User

GroupState = Literal["one", "none", "many"]  # "many" is no longer produced (one home group or none)
ADMIN = "keyconnect-admin"
GROUP_ADMIN = "keyconnect-group-admin"
HOME, ASK_ONLY = "home", "ask_only"
ACTIVE, SUSPENDED = "active", "suspended"

_state: dict[str, async_sessionmaker[AsyncSession] | None] = {"sessions": None}


def configure(sessions: async_sessionmaker[AsyncSession] | None) -> None:
    _state["sessions"] = sessions


def sessions() -> async_sessionmaker[AsyncSession]:
    """Process-wide session factory (from KEYCONNECT_DATABASE_URL unless `configure`d)."""
    made = _state["sessions"]
    if made is None:
        from .. import settings

        url = settings.load().require("database_url")
        made = async_sessionmaker(async_engine(url, pool_pre_ping=True), expire_on_commit=False)
        _state["sessions"] = made
    return made


def now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Resolved:
    """Principal fields from the records (docs/architecture.md: `identity.store.resolve`)."""

    user_id: str
    group_id: str | None  # the home group
    group_state: GroupState
    is_admin: bool
    enabled: bool  # status active
    group_admin_of: str | None = None
    status: str = ACTIVE


@dataclass(frozen=True)
class State:
    """One user's authorization state at one moment."""

    home: str | None = None
    active: bool = True  # status
    admin: bool = False
    group_admin_of: str | None = None
    ask: frozenset[str] = frozenset()

    def describe(self) -> dict[str, object]:
        out: dict[str, object] = {"home_group": self.home, "status": ACTIVE if self.active else SUSPENDED}
        if self.admin:
            out["admin"] = True
        if self.group_admin_of:
            out["group_admin_of"] = self.group_admin_of
        if self.ask:
            out["ask_groups"] = sorted(self.ask)
        return out


@dataclass(frozen=True)
class Transition:
    user_id: str
    old: State
    new: State
    created: bool = False

    @property
    def old_group(self) -> str | None:
        return self.old.home

    @property
    def new_group(self) -> str | None:
        return self.new.home

    @property
    def old_state(self) -> GroupState:
        return "one" if self.old.home else "none"

    @property
    def new_state(self) -> GroupState:
        return "one" if self.new.home else "none"

    @property
    def old_admin(self) -> bool:
        return self.old.admin

    @property
    def new_admin(self) -> bool:
        return self.new.admin

    @property
    def old_enabled(self) -> bool:
        return self.old.active

    @property
    def new_enabled(self) -> bool:
        return self.new.active

    @property
    def active(self) -> bool:
        """A home group and not suspended: may hold active keys and accounts."""
        return self.new.active and self.new.home is not None

    @property
    def was_active(self) -> bool:
        return self.old.active and self.old.home is not None

    @property
    def lost_ask(self) -> list[str]:
        """Ask-only groups the user no longer has while keeping the same home group."""
        if not (self.was_active and self.active and self.old.home == self.new.home):
            return []
        return sorted(self.old.ask - self.new.ask)

    @property
    def changed(self) -> bool:
        return self.old != self.new

    @property
    def group_changed(self) -> bool:
        return self.old.home != self.new.home


async def home_group(session: AsyncSession, user_id: str) -> str | None:
    q = select(Membership.group_id).where(Membership.user_id == user_id, Membership.kind == HOME)
    return (await session.execute(q)).scalar_one_or_none()


async def snapshot(session: AsyncSession, user_id: str) -> State:
    u = await session.get(User, user_id, populate_existing=True)
    if u is None:
        return State()
    rows = (
        await session.execute(select(Membership.group_id, Membership.kind).where(Membership.user_id == user_id))
    ).all()
    roles = (await session.execute(select(Role.role, Role.group_id).where(Role.user_id == user_id))).all()
    return State(
        home=next((g for g, k in rows if k == HOME), None),
        active=u.status == ACTIVE,
        admin=any(r == ADMIN for r, _ in roles),
        group_admin_of=next((g for r, g in roles if r == GROUP_ADMIN), None),
        ask=frozenset(g for g, k in rows if k == ASK_ONLY),
    )


async def resolve(user_id: str, session: AsyncSession | None = None) -> Resolved | None:
    """The caller's home group, roles and status from the records; None if the user never signed in."""
    if session is None:
        async with sessions()() as s:
            return await resolve(user_id, s)
    u = await session.get(User, user_id)
    if u is None:
        return None
    snap = await snapshot(session, user_id)
    return Resolved(
        u.id,
        snap.home,
        "one" if snap.home else "none",
        snap.admin,
        snap.active,
        snap.group_admin_of,
        u.status,
    )


async def ask_groups(session: AsyncSession, user_id: str) -> set[str]:
    """The user's ask-only groups while they are active with a home group (else none apply)."""
    s = await snapshot(session, user_id)
    if not s.active or s.home is None:
        return set()
    return set(s.ask)


async def active_admins(session: AsyncSession) -> int:
    q = (
        select(func.count())
        .select_from(Role)
        .join(User, User.id == Role.user_id)
        .where(Role.role == ADMIN, User.status == ACTIVE)
    )
    return int((await session.execute(q)).scalar_one())


def home_of(user_col=User.id):  # type: ignore[no-untyped-def]
    """Correlated scalar subquery: the home group id of `user_col` (NULL without one)."""
    m = aliased(Membership)  # its own alias: safe in queries that also join `memberships`
    return select(m.group_id).where(m.user_id == user_col, m.kind == HOME).correlate_except(m).scalar_subquery()
