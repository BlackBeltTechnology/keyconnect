"""Keycloak -> KeyConnect membership sync (identity, litellm-admin).

`user(id)` re-reads one user from the Keycloak admin API and applies it (event path: a replayed or
out-of-order event is harmless because only the current state is read). `full()` is the 5-minute
backstop: groups (rules, renames, deletions), then every known and Keycloak user. Each user change
runs its effects in the same transaction (keys, sharing ties, own accounts, audit), then the redis-kc
mirror is written and caches/sessions are told.
"""

import asyncio
import functools
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx
import redis.asyncio as aioredis
from keyconnect_plugin.events import AppEventType, Channel, publish_payload
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import audit
from ..db.models import Group, GroupSharingRules, Membership, OperatorAlert, User
from ..litellm_admin import deployments as deployments_mod
from ..litellm_admin import guard as guard_mod
from ..litellm_admin import keys as api_keys
from ..litellm_admin import reconcile as reconcile_mod
from ..litellm_admin import seats
from ..litellm_admin.client import LiteLLM, LiteLLMError
from ..litellm_admin.teams import ensure_team
from . import mirror, store, tenancy
from .keycloak import KeycloakAdmin, KeycloakUnavailable

log = logging.getLogger("keyconnect.identity")
INTERVAL_S = 300
RETRY_S = 30
PURGE_ATTEMPTS = 5


@dataclass
class Report:
    users: int = 0
    changed: list[str] = field(default_factory=list)
    groups_deleted: list[str] = field(default_factory=list)
    rule_errors: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _state(t: store.Transition, new: bool) -> dict[str, Any]:
    out: dict[str, Any]
    if new:
        out = {"group_state": t.new_state, "group_id": t.new_group, "enabled": t.new_enabled, "admin": t.new_admin}
        ask = t.new_ask
    else:
        out = {"group_state": t.old_state, "group_id": t.old_group, "enabled": t.old_enabled, "admin": t.old_admin}
        ask = t.old_ask
    if ask:
        out["ask_groups"] = sorted(ask)
    return out


async def alert(session: AsyncSession, incident: str, detail: dict[str, Any]) -> None:
    """Open an operator alert unless one is open for the incident (sender: WP-websec)."""
    q = select(OperatorAlert).where(OperatorAlert.incident == incident, OperatorAlert.resolved_at.is_(None))
    if (await session.execute(q)).scalar_one_or_none() is None:
        session.add(OperatorAlert(incident=incident, detail=detail))


class Sync:
    def __init__(
        self,
        kc: KeycloakAdmin,
        ll: LiteLLM,
        redis: aioredis.Redis,
        sessions: async_sessionmaker[AsyncSession],
    ):
        self.kc, self.ll, self.redis, self.sessions = kc, ll, redis, sessions
        self.lock = asyncio.Lock()  # serialises LiteLLM writes (sync, reconcile, key routes)
        self.purge_backoff_s = 5.0  # first retry wait of a background key delete, doubled per attempt
        self._purging: dict[str, asyncio.Task[None]] = {}

    def purge(self, *hashes: str) -> None:
        """Delete revoked (already blocked) keys in LiteLLM in the background, outside the lock: `/key/delete` can
        take minutes with a large spend table. Retried with backoff; what still fails is left to the next
        reconcile (`pending_delete`). One task per key per process."""
        for h in hashes:
            if h not in self._purging:
                task = asyncio.create_task(self._purge_one(h))
                self._purging[h] = task
                task.add_done_callback(functools.partial(self._purged, h))

    def _purged(self, khash: str, _task: "asyncio.Task[None]") -> None:
        self._purging.pop(khash, None)

    async def _purge_one(self, khash: str) -> None:
        for attempt in range(PURGE_ATTEMPTS):
            async with self.sessions() as session:
                try:
                    await api_keys.delete_revoked(session, self.ll, khash)
                    await session.commit()
                    return
                except (LiteLLMError, httpx.HTTPError) as e:
                    await session.commit()  # keeps the failed write-log row
                    log.warning("background delete of revoked key %s failed (%d): %s", khash[:12], attempt + 1, e)
            await asyncio.sleep(self.purge_backoff_s * 2**attempt)
        log.error("revoked key %s still in LiteLLM (blocked); the next reconcile retries the delete", khash[:12])

    async def drain(self) -> None:
        """Wait for the background deletes (tests, shutdown)."""
        while self._purging:
            await asyncio.gather(*self._purging.values(), return_exceptions=True)

    async def effects(
        self, session: AsyncSession, t: store.Transition, source: str, actor: str | None = None
    ) -> list[str]:
        """`actor`: the Keycloak admin who made the change (SPI `actor_id`); None -> "keycloak" (sync, self-service).
        Returns the hashes of keys revoked (blocked) here, to delete in the background after the commit."""
        revoked: list[str] = []
        if not t.changed:
            return revoked
        if t.active:
            group = await session.get(Group, t.new_group)
            assert group is not None
            team_id = await ensure_team(session, self.ll, group)
            await api_keys.move_user(session, self.ll, self.redis, t.user_id, group.id, team_id)
            if t.was_active and t.old_group != t.new_group:
                await tenancy.end_ties(session, t.user_id, "group_change")
                await tenancy.move_owned(session, t.user_id, group.id)
            elif not t.was_active:
                await tenancy.resume_owned(session, t.user_id, group.id)
            for gid in t.lost_ask:
                await tenancy.end_ties_with(session, t.user_id, gid)
        else:
            if t.old_enabled and not t.new_enabled:
                revoked = await api_keys.revoke_user(session, self.ll, self.redis, t.user_id)
            else:
                await api_keys.suspend_user(session, self.ll, self.redis, t.user_id)
            if t.was_active:
                await tenancy.end_ties(session, t.user_id, "group_change")
                await tenancy.pause_owned(session, t.user_id)
        if not t.created and (t.old_state, t.old_group) != (t.new_state, t.new_group):
            await tenancy.notify(
                session,
                t.user_id,
                AppEventType.MEMBERSHIP_CHANGED,
                {"group_id": t.new_group, "group_state": t.new_state},
            )
        audit.record(
            session,
            actor=actor or "keycloak",
            action="membership.change",
            source=source,
            object_type="user",
            object_id=t.user_id,
            group_id=t.new_group or t.old_group,
            before=None if t.created else _state(t, False),
            after=_state(t, True),
        )
        return revoked

    async def _after_commit(self, session: AsyncSession, t: store.Transition) -> None:
        u = await session.get(User, t.user_id)
        assert u is not None
        await mirror.write_user(self.redis, u, t.old_group)
        await tenancy.remirror(session, self.redis)
        if t.group_changed or t.old_enabled != t.new_enabled or t.old_admin != t.new_admin:
            await self.redis.publish(Channel.SESSIONS, publish_payload(user_id=t.user_id, reason="membership"))
            await api_keys.bust(self.redis, user_id=t.user_id)

    async def user(self, user_id: str, source: str = "keycloak", actor: str | None = None) -> store.Transition:
        """Re-read one user from Keycloak and apply it (events, first sign-in)."""
        snap = await self.kc.user(user_id)
        async with self.lock, self.sessions() as session:
            t = await store.apply_user(session, user_id, snap)
            revoked = await self.effects(session, t, source, actor)
            await session.commit()
            self.purge(*revoked)
            await self._after_commit(session, t)
        if t.old_admin != t.new_admin or (t.old_enabled != t.new_enabled and t.new_admin):
            await self.seats()
        return t

    async def seats(self) -> list[str]:
        async with self.lock, self.sessions() as session:
            seated = await seats.sync_seats(session, self.ll)
            await session.commit()
        return seated

    async def reconcile(self) -> reconcile_mod.Report:
        """Keys and teams, then account deployments, then the model group guard (litellm-admin)."""
        async with self.lock, self.sessions() as session:
            report = await reconcile_mod.reconcile(session, self.ll, self.redis)
            await session.commit()
        self.purge(*report.pending_delete)
        async with self.lock, self.sessions() as session:
            try:
                await deployments_mod.reconcile_deployments(session, self.ll)
            except (LiteLLMError, httpx.HTTPError) as e:  # nothing changed: the next pass retries
                log.error("deployment reconcile failed: %s", e)
                await session.rollback()
            else:
                await session.commit()
                await tenancy.remirror(session, self.redis)
        async with self.lock, self.sessions() as session:
            try:
                await guard_mod.guard(session, self.ll)
            except (LiteLLMError, httpx.HTTPError) as e:
                log.error("model group guard failed: %s", e)
                await session.rollback()
            else:
                await session.commit()
        return report

    async def groups(self, report: Report | None = None, actor: str | None = None) -> Report:
        report = report or Report()
        snaps = await self.kc.groups()
        teams = await self.ll.list_teams()
        async with self.lock, self.sessions() as session:
            changed_rules: dict[str, dict[str, Any]] = {}
            for g in snaps:
                row, _ = await store.apply_group(session, g)
                old = await session.get(GroupSharingRules, g.id)
                old_rules = dict(old.rules) if old is not None and old.valid else None
                parsed = await store.apply_rules(session, g.id, g.sharing_raw)
                if parsed.error is None and parsed.rules != old_rules:
                    await tenancy.apply_bounds(session, g.id)  # lowered bounds clamp stored values
                changed_rules[g.id] = parsed.rules
                if parsed.error:
                    report.rule_errors[g.id] = parsed.error
                    log.error("group %s: invalid keyconnect.sharing kept last valid: %s", g.id, parsed.error)
                    await alert(session, f"sharing_rules_invalid:{g.id}", {"group_id": g.id, "error": parsed.error})
                if g.parent_id is None:
                    await ensure_team(session, self.ll, row, teams)
            report.groups_deleted = await store.mark_groups_deleted(session, {g.id for g in snaps})
            for gid in report.groups_deleted:
                audit.record(
                    session,
                    actor=actor or "keycloak",
                    action="group.delete",
                    source="sync",
                    object_type="group",
                    object_id=gid,
                    group_id=gid,
                )
            await session.commit()
        for gid, rules in changed_rules.items():
            await mirror.write_rules(self.redis, gid, rules)
        for gid in report.groups_deleted:
            await mirror.drop_group(self.redis, gid)
        return report

    async def group_members_resync(self, group_id: str, actor: str | None = None) -> None:
        """Re-read every user the store has in the group (group deleted: memberships vanished)."""
        async with self.sessions() as session:
            q = select(Membership.user_id).where(Membership.group_id == group_id)
            user_ids = sorted(set((await session.execute(q)).scalars()))
        for uid in user_ids:
            await self.user(uid, actor=actor)

    async def full(self) -> Report:
        report = await self.groups()
        async with self.sessions() as session:
            known = set((await session.execute(select(User.id))).scalars())
        ids = known | set(await self.kc.user_ids())
        for uid in sorted(ids):
            try:
                t = await self.user(uid, source="sync")
            except KeycloakUnavailable:
                raise
            except Exception as e:  # one bad user must not stop the backstop for everyone else
                log.exception("sync of user %s failed", uid)
                report.errors.append(f"{uid}: {e}")
                continue
            report.users += 1
            if t.changed:
                report.changed.append(uid)
        await self.seats()  # seats are re-checked on every full sync
        return report

    async def tick(self, interval_s: float = INTERVAL_S, retry_s: float = RETRY_S) -> float:
        """One full sync + reconcile; returns the wait before the next one. Keycloak unreachable changes
        nothing (last state and rules stay) and keeps one `keycloak_unreachable` alert open until a sync works."""
        try:
            report = await self.full()
            log.info("membership sync: %d users, %d changed", report.users, len(report.changed))
            await self._keycloak_alert(None)
            await self.reconcile()
        except KeycloakUnavailable as e:
            log.error("membership sync skipped, Keycloak unavailable: %s", e)
            await self._keycloak_alert(str(e))
            return min(retry_s, interval_s)
        except Exception:
            log.exception("membership sync failed")
            return min(retry_s, interval_s)
        return interval_s

    async def _keycloak_alert(self, error: str | None) -> None:
        async with self.sessions() as session:
            if error is not None:
                await alert(session, "keycloak_unreachable", {"error": error[:500]})
            else:
                q = select(OperatorAlert).where(
                    OperatorAlert.incident == "keycloak_unreachable", OperatorAlert.resolved_at.is_(None)
                )
                for a in (await session.execute(q)).scalars():
                    a.resolved_at = store.now()
            await session.commit()

    async def run_forever(self, interval_s: float = INTERVAL_S, retry_s: float = RETRY_S) -> None:
        """Full sync every `interval_s`; after a failure (e.g. Keycloak still starting) retry after `retry_s`."""
        while True:
            await asyncio.sleep(await self.tick(interval_s, retry_s))
