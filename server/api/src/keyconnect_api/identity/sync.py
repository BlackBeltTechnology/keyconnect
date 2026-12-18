"""LiteLLM side of the membership records (identity, litellm-admin): key and team convergence, seats, reconcile.

`Sync` serialises LiteLLM writes (`lock`) for the membership service (`membership.py`), the key routes and the
5-minute `reconcile` loop. Nothing here reads Keycloak (keyconnect-owns-membership D9): `converge_user` puts a user's
keys where the records say (home team, blocked without a home group or when suspended); `retry_pending` re-runs
effects that failed after their change committed (`membership_effects_pending`, D2).
"""

import asyncio
import functools
import logging
from typing import Any

import httpx
import redis.asyncio as aioredis
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import ApiKey, Group, GroupSharingRules, MembershipEffectPending, OperatorAlert, User
from ..litellm_admin import deployments as deployments_mod
from ..litellm_admin import guard as guard_mod
from ..litellm_admin import keys as api_keys
from ..litellm_admin import reconcile as reconcile_mod
from ..litellm_admin import seats
from ..litellm_admin.client import LiteLLM, LiteLLMError
from ..litellm_admin.teams import ensure_team
from . import mirror, store, tenancy
from . import rules as sharing_rules

log = logging.getLogger("keyconnect.identity")
INTERVAL_S = 300
RETRY_S = 30
PURGE_ATTEMPTS = 5


async def alert(session: AsyncSession, incident: str, detail: dict[str, Any]) -> None:
    """Open an operator alert unless one is open for the incident (sender: WP-websec)."""
    q = select(OperatorAlert).where(OperatorAlert.incident == incident, OperatorAlert.resolved_at.is_(None))
    if (await session.execute(q)).scalar_one_or_none() is None:
        session.add(OperatorAlert(incident=incident, detail=detail))


class Sync:
    def __init__(self, ll: LiteLLM, redis: aioredis.Redis, sessions: async_sessionmaker[AsyncSession]):
        self.ll, self.redis, self.sessions = ll, redis, sessions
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

    async def converge_user(self, session: AsyncSession, user_id: str) -> None:
        """Keys where the records say: active with a home group -> in its team and unblocked; else blocked."""
        state = await store.snapshot(session, user_id)
        if state.active and state.home:
            group = await session.get(Group, state.home)
            assert group is not None
            team_id = await ensure_team(session, self.ll, group)
            await api_keys.move_user(session, self.ll, self.redis, user_id, group.id, team_id)
        else:
            await api_keys.suspend_user(session, self.ll, self.redis, user_id)

    async def converge_group(self, session: AsyncSession, group_id: str) -> None:
        """A live group has its team (alias = name) and its rules in redis-kc; a deleted one is dropped. Providers
        shared with all groups follow (D18: listed in each live group with its cap)."""
        from ..accounts import shared

        group = await session.get(Group, group_id)
        if group is None or group.deleted_at is not None:
            await mirror.drop_group(self.redis, group_id)
            await shared.mirror_caps(session, self.redis)
            return
        await ensure_team(session, self.ll, group, await self.ll.list_teams())
        row = await session.get(GroupSharingRules, group_id)
        await mirror.write_rules(self.redis, group_id, row.rules if row and row.valid else sharing_rules.DEFAULTS)
        await shared.mirror_caps(session, self.redis)

    async def mirror_user(self, session: AsyncSession, user_id: str, old_group: str | None) -> None:
        u = await session.get(User, user_id)
        if u is not None:
            await mirror.write_user(self.redis, u, await store.snapshot(session, user_id), old_group)

    async def retry_pending(self) -> list[str]:
        """Re-run effects that failed after their change committed; returns the objects still pending."""
        async with self.sessions() as session:
            rows = list((await session.execute(select(MembershipEffectPending))).scalars())
        left: list[str] = []
        for row in rows:
            try:
                async with self.lock, self.sessions() as session:
                    if row.object_type == "user":
                        await self.converge_user(session, row.object_id)
                        await session.commit()
                        await self.mirror_user(session, row.object_id, None)
                        await tenancy.remirror(session, self.redis)
                    else:
                        await self.converge_group(session, row.object_id)
                        await session.commit()
            except Exception as e:  # stays pending: the next pass retries
                log.warning("pending %s effect %s still failing: %s", row.object_type, row.object_id, e)
                await pending(self.sessions, row.object_type, row.object_id, str(e))
                left.append(f"{row.object_type}:{row.object_id}")
                continue
            async with self.sessions() as session:
                await session.execute(delete(MembershipEffectPending).where(MembershipEffectPending.id == row.id))
                await session.commit()
        return left

    async def converge_all(self) -> list[str]:
        """Users whose key rows disagree with the records (a key effect lost without a pending row): converge."""
        home = store.home_of(ApiKey.user_id)
        q = (
            select(ApiKey.user_id)
            .join(User, User.id == ApiKey.user_id)
            .where(
                ApiKey.status != "revoked",
                (((User.status != store.ACTIVE) | home.is_(None)) & (ApiKey.status == "active"))
                | (
                    (User.status == store.ACTIVE)
                    & home.is_not(None)
                    & ((ApiKey.status == "suspended") | (ApiKey.group_id != home))
                ),
            )
            .distinct()
        )
        async with self.sessions() as session:
            user_ids = sorted(set((await session.execute(q)).scalars()))
        for uid in user_ids:
            try:
                async with self.lock, self.sessions() as session:
                    await self.converge_user(session, uid)
                    await session.commit()
            except (LiteLLMError, httpx.HTTPError) as e:
                log.error("key convergence of %s failed: %s", uid, e)
        return user_ids

    async def tick(self, interval_s: float = INTERVAL_S, retry_s: float = RETRY_S) -> float:
        """One reconcile pass (pending effects, key convergence, seats, LiteLLM drift); returns the next wait."""
        try:
            await self.retry_pending()
            await self.converge_all()
            await self.seats()
            await self.reconcile()
        except Exception:
            log.exception("reconcile failed")
            return min(retry_s, interval_s)
        return interval_s

    async def run_forever(self, interval_s: float = INTERVAL_S, retry_s: float = RETRY_S) -> None:
        """Reconcile every `interval_s` (no Keycloak membership sync); after a failure retry after `retry_s`."""
        while True:
            await asyncio.sleep(await self.tick(interval_s, retry_s))


async def pending(sessions: async_sessionmaker[AsyncSession], object_type: str, object_id: str, error: str) -> None:
    """Record (or bump) a failed effect for reconcile (D2)."""
    stmt = (
        pg_insert(MembershipEffectPending)
        .values(object_type=object_type, object_id=object_id, attempts=1, last_error=error[:2000])
        .on_conflict_do_update(
            index_elements=["object_type", "object_id"],
            set_={
                "attempts": MembershipEffectPending.attempts + 1,
                "last_error": error[:2000],
                "updated_at": store.now(),
            },
        )
    )
    async with sessions() as session:
        await session.execute(stmt)
        await session.commit()
