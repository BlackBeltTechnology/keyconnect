"""Membership service (membership "Membership changes apply at once", keyconnect-owns-membership D2).

One call per change: group create/rename/delete, home group, ask-only add/remove, role grant/remove,
suspend/restore, sign-in upsert and the first admin. Each call writes the records and its audit event in ONE
transaction, then (after the commit) runs the effects before answering:
1. sharing and own accounts (`tenancy`: ties end, accounts move/pause/resume, notices) in their own transaction;
2. LiteLLM keys and teams (`Sync.converge_user` / `converge_group`) under the LiteLLM write lock;
3. the `redis-kc` mirror, session and key-cache busts; seats when an admin changed.
An effect that fails after the commit is written to `membership_effects_pending` and retried by reconcile; the change
itself stands (the records are the truth and every request reads them). Authorization (realm admin, group admin
scope) and rate limits run in the routes, before the call. Lockout guard: no change may leave no active
`keyconnect-admin` ("Appoint another admin first").
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from keyconnect_plugin.events import AppEventType, Channel, publish_payload
from keyconnect_plugin.ledger import client as ledger_client
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import audit
from ..db.models import Group, GroupSharingRules, Membership, Role, User
from ..errors import Code, KeyConnectError, suspended
from ..litellm_admin import keys as api_keys
from . import mirror, store, tenancy
from . import rules as sharing_rules
from .sync import Sync, pending

log = logging.getLogger("keyconnect.identity")

ADMIN, GROUP_ADMIN = store.ADMIN, store.GROUP_ADMIN
LAST_ADMIN = "Appoint another admin first"
CHANGED = "Changed by someone else, reload"
NAME_MAX = 64
_GUARD_LOCK = 0x6B63_6164  # pg advisory lock: admin-count guard ("kcad")

Hook = Callable[[str], Awaitable[None]]


def _conflict(message: str) -> KeyConnectError:
    return KeyConnectError(409, Code.CONFLICT, message)


def _bad(message: str) -> KeyConnectError:
    return KeyConnectError(400, Code.BAD_REQUEST, message)


def _not_found(what: str) -> KeyConnectError:
    return KeyConnectError(404, Code.NOT_FOUND, f"{what} not found")


def rules_token(rules: dict[str, Any]) -> str:
    """Compare token of a group's stored rules (D6): a save names the rules it was based on."""
    return hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()[:24]


Claim = Callable[[AsyncSession], Awaitable[None]]


@dataclass(frozen=True)
class Actor:
    """Who makes the change and through what (audit `actor`, `source`)."""

    user_id: str
    source: str  # "LiteLLM plugin", "web (group admin)", "configuration", "sign-in", ...


class MembershipService:
    """`sync`: the LiteLLM side (or a getter, built on first use: a sign-in without a role change needs no LiteLLM)."""

    def __init__(
        self,
        sync: Sync | Callable[[], Sync],
        end_sessions: Hook | None = None,
        sessions: async_sessionmaker[AsyncSession] | None = None,
    ):
        self._sync = sync
        if sessions is None:
            assert isinstance(sync, Sync)
            sessions = sync.sessions
        self.sessions = sessions
        self.end_sessions = end_sessions  # suspension: web sessions + desktop offline sessions (D5)

    @property
    def sync(self) -> Sync:
        if not isinstance(self._sync, Sync):
            self._sync = self._sync()
        return self._sync

    # ------------------------------------------------------------------ users
    async def _user(self, session: AsyncSession, user_id: str) -> User:
        u = await session.get(User, user_id)
        if u is None:
            raise _not_found("Person")
        return u

    async def _live_group(self, session: AsyncSession, group_id: str) -> Group:
        g = await session.get(Group, group_id)
        if g is None or g.deleted_at is not None:
            raise _not_found("Group")
        return g

    async def _group_name(self, session: AsyncSession, group_id: str | None) -> str:
        g = await session.get(Group, group_id) if group_id else None
        return g.name if g else ""

    async def _role_words(self, session: AsyncSession, s: store.State) -> str:
        words = []
        if s.admin:
            words.append("realm admin")
        if s.group_admin_of:
            words.append(f"group admin of {await self._group_name(session, s.group_admin_of)}")
        return " and ".join(words) or "member"

    async def _guard_admins(self, session: AsyncSession) -> None:
        if await store.active_admins(session) == 0:
            raise _conflict(LAST_ADMIN)

    async def _change(
        self,
        actor: Actor,
        user_id: str,
        action: str,
        mutate: Callable[[AsyncSession, User], Awaitable[None]],
        *,
        guard: bool = False,
        words: bool = False,
        note: dict[str, Any] | None = None,
        audit_group: str | None = None,
    ) -> store.Transition:
        """One audited user change: rows + audit in one transaction, then the effects. `note` is added to the
        audit `after` (e.g. the invite or link id); `audit_group` files the row under that group (ask-only)."""
        async with self.sessions() as session:
            if guard:
                await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _GUARD_LOCK})
            u = await self._user(session, user_id)
            before = await store.snapshot(session, user_id)
            await mutate(session, u)
            await session.flush()
            after = await store.snapshot(session, user_id)
            t = store.Transition(user_id, before, after)
            if not t.changed:
                await session.rollback()
                return t
            if guard and before.admin and before.active:
                await self._guard_admins(session)
            b, a = before.describe(), after.describe()
            if words:
                b["role"], a["role"] = await self._role_words(session, before), await self._role_words(session, after)
            if note:
                a.update(note)
            audit.record(
                session,
                actor=actor.user_id,
                action=action,
                source=actor.source,
                object_type="user",
                object_id=user_id,
                group_id=audit_group or after.home or before.home,
                before=b,
                after=a,
            )
            await session.commit()
        await self.apply(t)
        return t

    async def apply(self, t: store.Transition) -> None:
        """The effects of a committed user change (also used for each member of a deleted group)."""
        if t.changed:
            await self._shared_state(t)
        try:
            async with self.sync.lock, self.sessions() as session:
                await self.sync.converge_user(session, t.user_id)
                await session.commit()
        except Exception as e:  # LiteLLM down: reconcile re-applies keys from the records
            log.error("key effects of %s failed after commit: %s", t.user_id, e)
            await pending(self.sessions, "user", t.user_id, str(e))
        try:
            async with self.sessions() as session:
                await self.sync.mirror_user(session, t.user_id, t.old_group)
            if t.group_changed or t.old_enabled != t.new_enabled or t.old_admin != t.new_admin:
                await ledger_client.publish(
                    self.sync.redis, Channel.SESSIONS, publish_payload(user_id=t.user_id, reason="membership")
                )
                await api_keys.bust(self.sync.redis, user_id=t.user_id)
        except Exception as e:  # redis-kc down: rehydrated at start, rewritten by reconcile
            log.error("redis-kc mirror of %s failed after commit: %s", t.user_id, e)
            await pending(self.sessions, "user", t.user_id, str(e))
        if t.old_enabled and not t.new_enabled and self.end_sessions is not None:
            try:
                await self.end_sessions(t.user_id)
            except Exception as e:
                log.error("ending sessions of suspended %s failed: %s", t.user_id, e)
        if t.old_admin != t.new_admin or (t.old_enabled != t.new_enabled and (t.old_admin or t.new_admin)):
            try:
                await self.sync.seats()
            except Exception as e:
                log.error("seat sync failed (reconcile retries): %s", e)

    async def _shared_state(self, t: store.Transition) -> None:
        """Sharing ties, own accounts and the owner notice (records-only effects, own transaction)."""
        async with self.sessions() as session:
            if t.active:
                if t.was_active and t.old_group != t.new_group:
                    await tenancy.end_ties(session, t.user_id, "group_change")
                    await tenancy.move_owned(session, t.user_id, str(t.new_group))
                elif not t.was_active:
                    await tenancy.resume_owned(session, t.user_id, str(t.new_group))
                for gid in t.lost_ask:
                    await tenancy.end_ties_with(session, t.user_id, gid)
            elif t.was_active:
                await tenancy.end_ties(session, t.user_id, "group_change")
                await tenancy.pause_owned(session, t.user_id)
            if t.group_changed and not t.created:
                await tenancy.notify(
                    session,
                    t.user_id,
                    AppEventType.MEMBERSHIP_CHANGED,
                    {"group_id": t.new_group, "group_state": t.new_state},
                )
            await session.commit()
            try:
                await tenancy.remirror(session, self.sync.redis)
            except Exception as e:
                log.error("account mirror of %s failed after commit: %s", t.user_id, e)
                await pending(self.sessions, "user", t.user_id, str(e))

    # ------------------------------------------------------------------ home group and ask-only
    async def set_home(self, actor: Actor, user_id: str, group_id: str | None) -> store.Transition:
        """Realm admin: set, change or remove a person's home group. A group admin role ends with the old home."""

        async def mutate(session: AsyncSession, u: User) -> None:
            if group_id is not None:
                await self._live_group(session, group_id)
            current = await store.home_group(session, user_id)
            if current == group_id:
                return
            await session.execute(
                delete(Role).where(Role.user_id == user_id, Role.role == GROUP_ADMIN)
            )  # group admin of the old home group ends in the same request
            await session.execute(delete(Membership).where(Membership.user_id == user_id, Membership.kind == "home"))
            if group_id is not None:
                await session.execute(
                    delete(Membership).where(Membership.user_id == user_id, Membership.group_id == group_id)
                )  # an ask-only membership of the new home group becomes the home membership
                session.add(Membership(user_id=user_id, group_id=group_id, kind="home"))

        return await self._change(actor, user_id, "membership.home", mutate, words=True)

    async def add_ask_only(self, actor: Actor, user_id: str, group_id: str) -> store.Transition:
        async def mutate(session: AsyncSession, u: User) -> None:
            await self._live_group(session, group_id)
            row = await session.get(Membership, (user_id, group_id))
            if row is not None and row.kind == "home":
                raise _conflict("This is their home group")
            if row is None:
                session.add(Membership(user_id=user_id, group_id=group_id, kind="ask_only"))

        return await self._change(actor, user_id, "membership.ask_only.add", mutate, audit_group=group_id)

    async def remove_ask_only(self, actor: Actor, user_id: str, group_id: str) -> store.Transition:
        async def mutate(session: AsyncSession, u: User) -> None:
            row = await session.get(Membership, (user_id, group_id))
            if row is not None and row.kind == "ask_only":
                await session.delete(row)

        return await self._change(actor, user_id, "membership.ask_only.remove", mutate, audit_group=group_id)

    async def join(
        self, actor: Actor, user_id: str, group_id: str, claim: Claim | None = None, note: dict[str, Any] | None = None
    ) -> store.Transition:
        """Accept an invite link (group-administration D17): the group becomes the home group when the
        user has none, else an ask-only membership. `claim` (the link's use count, one atomic
        UPDATE that raises when the link is gone) runs in the same transaction, after the membership checks, so a
        member never uses a slot. Suspended: refused, nothing changes."""

        async def mutate(session: AsyncSession, u: User) -> None:
            if u.status != store.ACTIVE:
                raise suspended()
            g = await self._live_group(session, group_id)
            if await session.get(Membership, (user_id, group_id)) is not None:
                raise _conflict(f"You are already in {g.name}")
            if claim is not None:
                await claim(session)
            kind = store.ASK_ONLY if await store.home_group(session, user_id) else store.HOME
            session.add(Membership(user_id=user_id, group_id=group_id, kind=kind))

        return await self._change(actor, user_id, "membership.join", mutate, note=note, audit_group=group_id)

    # ------------------------------------------------------------------ roles
    async def grant(self, actor: Actor, user_id: str, role: str) -> store.Transition:
        """`keyconnect-admin`, or `keyconnect-group-admin` of the person's home group."""
        if role not in (ADMIN, GROUP_ADMIN):
            raise _bad("Unknown role")

        async def mutate(session: AsyncSession, u: User) -> None:
            if await session.get(Role, (user_id, role)) is not None:
                return
            group_id = None
            if role == GROUP_ADMIN:
                group_id = await store.home_group(session, user_id)
                if group_id is None:
                    raise _conflict("Set their home group first")
            session.add(Role(user_id=user_id, role=role, group_id=group_id, granted_by=actor.user_id))

        return await self._change(actor, user_id, "role.grant", mutate, words=True)

    async def remove_role(self, actor: Actor, user_id: str, role: str) -> store.Transition:
        async def mutate(session: AsyncSession, u: User) -> None:
            await session.execute(delete(Role).where(Role.user_id == user_id, Role.role == role))

        return await self._change(actor, user_id, "role.remove", mutate, guard=role == ADMIN, words=True)

    # ------------------------------------------------------------------ suspension
    async def suspend(self, actor: Actor, user_id: str) -> store.Transition:
        async def mutate(session: AsyncSession, u: User) -> None:
            if u.status != store.SUSPENDED:
                u.status, u.suspended_at = store.SUSPENDED, store.now()

        return await self._change(actor, user_id, "user.suspend", mutate, guard=True)

    async def restore(self, actor: Actor, user_id: str) -> store.Transition:
        async def mutate(session: AsyncSession, u: User) -> None:
            u.status, u.suspended_at = store.ACTIVE, None

        return await self._change(actor, user_id, "user.restore", mutate)

    # ------------------------------------------------------------------ groups
    @staticmethod
    def _clean_name(name: str) -> str:
        name = " ".join(name.split())
        if not name or len(name) > NAME_MAX:
            raise _bad(f"A group name has 1 to {NAME_MAX} characters")
        return name

    async def _name_free(self, session: AsyncSession, name: str, except_id: str | None = None) -> None:
        q = select(Group.id).where(func.lower(Group.name) == name.lower(), Group.deleted_at.is_(None))
        if except_id:
            q = q.where(Group.id != except_id)
        if (await session.execute(q)).first() is not None:
            raise _conflict(f"A group named {name} already exists")

    async def _commit_name(self, session: AsyncSession, name: str) -> None:
        try:
            await session.commit()
        except IntegrityError:  # `uq_groups_live_name`: the same name at the same moment (a double click)
            raise _conflict(f"A group named {name} already exists") from None

    async def _group_effects(self, group_id: str) -> None:
        try:
            async with self.sync.lock, self.sessions() as session:
                await self.sync.converge_group(session, group_id)
                await session.commit()
        except Exception as e:
            log.error("team/rules effects of group %s failed after commit: %s", group_id, e)
            await pending(self.sessions, "group", group_id, str(e))

    async def create_group(self, actor: Actor, name: str) -> str:
        name = self._clean_name(name)
        gid = str(uuid.uuid4())
        async with self.sessions() as session:
            await self._name_free(session, name)
            session.add(Group(id=gid, name=name))
            audit.record(
                session,
                actor=actor.user_id,
                action="group.create",
                source=actor.source,
                object_type="group",
                object_id=gid,
                group_id=gid,
                after={"name": name},
            )
            await self._commit_name(session, name)
        await self._group_effects(gid)
        return gid

    async def rename_group(self, actor: Actor, group_id: str, name: str) -> None:
        name = self._clean_name(name)
        async with self.sessions() as session:
            g = await self._live_group(session, group_id)
            if g.name == name:
                return
            await self._name_free(session, name, group_id)
            before, g.name = g.name, name
            audit.record(
                session,
                actor=actor.user_id,
                action="group.rename",
                source=actor.source,
                object_type="group",
                object_id=group_id,
                group_id=group_id,
                before={"name": before},
                after={"name": name},
            )
            await self._commit_name(session, name)
        await self._group_effects(group_id)

    async def delete_group(self, actor: Actor, group_id: str) -> list[str]:
        """Members lose the home group (keys blocked, accounts paused, one notice per owner), ask-only members lose
        the membership, group admin roles end. Returns the affected user ids."""
        async with self.sessions() as session:
            g = await self._live_group(session, group_id)
            q = select(Membership.user_id).where(Membership.group_id == group_id)
            user_ids = sorted(set((await session.execute(q)).scalars()))
            befores = {uid: await store.snapshot(session, uid) for uid in user_ids}
            await session.execute(delete(Role).where(Role.role == GROUP_ADMIN, Role.group_id == group_id))
            await session.execute(delete(Membership).where(Membership.group_id == group_id))
            g.deleted_at = store.now()
            await session.flush()
            transitions = [store.Transition(uid, befores[uid], await store.snapshot(session, uid)) for uid in user_ids]
            audit.record(
                session,
                actor=actor.user_id,
                action="group.delete",
                source=actor.source,
                object_type="group",
                object_id=group_id,
                group_id=group_id,
                before={"name": g.name, "members": len(user_ids)},
            )
            for t in transitions:
                audit.record(
                    session,
                    actor=actor.user_id,
                    action="membership.group_deleted",
                    source=actor.source,
                    object_type="user",
                    object_id=t.user_id,
                    group_id=group_id,
                    before=t.old.describe(),
                    after=t.new.describe(),
                )
            await session.commit()
        for t in transitions:
            await self.apply(t)
        await self._group_effects(group_id)
        return user_ids

    @staticmethod
    def _stored_rules(row: GroupSharingRules | None) -> dict[str, Any]:
        return sharing_rules.effective(row)

    async def get_rules(self, group_id: str) -> dict[str, Any]:
        """A live group's effective rules (stored, else the realm defaults)."""
        async with self.sessions() as session:
            await self._live_group(session, group_id)
            return self._stored_rules(await session.get(GroupSharingRules, group_id))

    async def set_rules(
        self,
        actor: Actor,
        group_id: str,
        rules: dict[str, Any],
        expected: str | None = None,
        action: str = "group.rules",
    ) -> dict[str, Any]:
        """A group's sharing rules (litellm-admin "Sharing rules stored per group by KeyConnect"): validated over the
        realm defaults; an invalid value is refused (400, the stored rules stay). `expected` = `rules_token` of the
        rules the caller read: another save in between gets 409 `CHANGED` (D6). Lowered bounds clamp stored limits
        and gifts in the same transaction (`sharing.apply_bounds`, D10); the effective rules (with the spare order)
        are in redis-kc before the answer, LiteLLM or not (task 8.15)."""
        parsed = sharing_rules.parse(json.dumps(rules), None)
        if parsed.error is not None:
            raise _bad(f"Invalid sharing rules: {parsed.error}")
        async with self.sessions() as session:
            await self._live_group(session, group_id)
            await session.execute(select(Group.id).where(Group.id == group_id).with_for_update())
            row = await session.get(GroupSharingRules, group_id)
            before = self._stored_rules(row)
            if expected is not None and rules_token(before) != expected:
                raise _conflict(CHANGED)
            if before == parsed.rules:
                return before
            if row is None:
                session.add(GroupSharingRules(group_id=group_id, rules=parsed.rules, raw=json.dumps(rules), valid=True))
            else:
                row.rules, row.raw, row.valid, row.updated_at = parsed.rules, json.dumps(rules), True, store.now()
            await session.flush()
            await tenancy.apply_bounds(session, group_id)
            audit.record(
                session,
                actor=actor.user_id,
                action=action,
                source=actor.source,
                object_type="group",
                object_id=group_id,
                group_id=group_id,
                before=before,
                after=parsed.rules,
            )
            await session.commit()
            try:
                await tenancy.remirror(session, self.sync.redis)
            except Exception as e:
                log.error("account mirror after the rules of %s failed: %s", group_id, e)
        try:  # the rules only touch redis-kc (the team is unchanged): no LiteLLM call, no lock
            await mirror.write_rules(self.sync.redis, group_id, parsed.rules)
        except Exception as e:
            log.error("redis-kc rules of %s failed after commit: %s", group_id, e)
            await pending(self.sessions, "group", group_id, str(e))
        return parsed.rules

    # ------------------------------------------------------------------ people added by a realm admin
    async def add_person(
        self, actor: Actor, user_id: str, *, email: str, name: str, home: str, group_admin: bool = False
    ) -> store.Transition:
        """Realm admin "Add people" (admin-plugin, D21): the Keycloak user already exists (created by the caller with
        a temporary password); the KeyConnect user, its home membership and optionally the group admin role are
        written in one transaction with one audit event "user.add" ("Person added"), then the effects run."""
        async with self.sessions() as session:
            await self._live_group(session, home)
            if await session.get(User, user_id) is not None:
                raise _conflict("Someone with this email is already in KeyConnect.")
            session.add(
                User(
                    id=user_id,
                    username=email,
                    email=email,
                    email_verified=True,
                    display_name=name,
                    synced_at=store.now(),
                )
            )
            await session.flush()
            before = store.State()
            session.add(Membership(user_id=user_id, group_id=home, kind="home"))
            if group_admin:
                session.add(Role(user_id=user_id, role=GROUP_ADMIN, group_id=home, granted_by=actor.user_id))
            await session.flush()
            after = await store.snapshot(session, user_id)
            audit.record(
                session,
                actor=actor.user_id,
                action="user.add",
                source=actor.source,
                object_type="user",
                object_id=user_id,
                group_id=home,
                after={**after.describe(), "name": name, "email": email},
            )
            await session.commit()
        t = store.Transition(user_id, before, after, created=True)
        await self.apply(t)
        return t

    # ------------------------------------------------------------------ sign-in
    async def signed_in(
        self,
        user_id: str,
        *,
        email: str | None,
        email_verified: bool,
        name: str | None,
        username: str | None,
        first_admin_email: str | None = None,
    ) -> store.Transition | None:
        """OIDC callback (D3): upsert the user from `sub`; the email with whether Keycloak
        verified it (a sign-up is not). Then the first admin (D4):
        while no active realm admin exists, a verified email equal (case-insensitive) to the setting gets
        `keyconnect-admin` (and is restored if suspended), audited with source "configuration"."""
        address = (email or "").strip()
        verified = address if email_verified else ""
        async with self.sessions() as session:
            u = await session.get(User, user_id)
            if u is None:
                u = User(id=user_id, username=username or user_id, display_name=name or username or user_id)
                session.add(u)
            if username:
                u.username = username
            if name:
                u.display_name = name
            if email is not None:  # no email claim (scope not granted): the stored one stays
                u.email, u.email_verified = address or None, bool(verified)
            u.synced_at = store.now()
            await session.commit()
        if not (verified and first_admin_email and verified.lower() == first_admin_email.strip().lower()):
            return None
        return await self._first_admin(user_id)

    async def _first_admin(self, user_id: str) -> store.Transition | None:
        async with self.sessions() as session:
            await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _GUARD_LOCK})
            if await store.active_admins(session) > 0:
                return None
            u = await self._user(session, user_id)
            before = await store.snapshot(session, user_id)
            u.status, u.suspended_at = store.ACTIVE, None
            if await session.get(Role, (user_id, ADMIN)) is None:
                session.add(Role(user_id=user_id, role=ADMIN, granted_by="config"))
            await session.flush()
            after = await store.snapshot(session, user_id)
            audit.record(
                session,
                actor="config",
                action="role.grant",
                source="configuration",
                object_type="user",
                object_id=user_id,
                group_id=after.home,
                before={**before.describe(), "role": "member"},
                after={**after.describe(), "role": "realm admin"},
            )
            await session.commit()
        t = store.Transition(user_id, before, after)
        await self.apply(t)
        return t
