"""Accounts background service (registered in `services._register_all`).

Start: provider definitions to the DB, then pending pairs left by a crash are adopted. Every `TICK_S`:
due refreshes (80% of an access token in use, keep-alive for idle ones, backoff after a failure),
"refresh failing" once a token expires while refresh fails, retries of failed deployment token writes
and of failed disconnect deletes; usage polls of every active account with a usage endpoint (15 min each, jittered;
waited-for ones without jitter); hourly the
"expiring soon" check.
"""

import asyncio
import contextlib
import logging
import uuid

from keyconnect_plugin.ledger import keys
from sqlalchemy import select

from ..db.models import Account, AccountCredential, PendingRefresh, User
from . import allowlist, definitions, disconnect, plans, quota, refresh, schedule, signals, store
from . import service as service_mod
from .service import Deps

log = logging.getLogger("keyconnect.accounts.runner")
TICK_S = 5.0
EXPIRY_CHECK_S = 3600.0
_state: dict[str, object] = {}


async def recover(deps: Deps) -> int:
    """Adopt every pending pair (rotated tokens survive a crash); `refresh_account` tries it first."""
    async with deps.sessions() as s:
        ids = list((await s.execute(select(PendingRefresh.account_id))).scalars())
    for aid in ids:
        await refresh.refresh_account(deps, aid)
    return len(ids)


async def _last_use_ms(deps: Deps, aid: uuid.UUID) -> int:
    top = await deps.redis.zrevrange(keys.active(account_id=str(aid)), 0, 0, withscores=True)
    return int(top[0][1]) if top else 0


async def _due(deps: Deps) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    """(accounts to refresh, accounts whose token expired while refresh fails)."""
    now = deps.now()
    q = (
        select(Account.id, Account.status, AccountCredential, User.status, User.suspended_at)
        .join(AccountCredential, AccountCredential.account_id == Account.id)
        .outerjoin(User, User.id == Account.owner_id)  # a group account (D24) has no owner: always kept alive
        .where(Account.status.notin_(refresh.NOT_REFRESHED), AccountCredential.deployment_synced.is_(True))
    )
    async with deps.sessions() as s:
        rows = (await s.execute(q)).all()
    due, failing = [], []
    for aid, status, cred, owner_status, suspended_at in rows:
        nxt = cred.next_refresh_at.timestamp() if cred.next_refresh_at else None
        exp = cred.access_expires_at.timestamp() if cred.access_expires_at else None
        if cred.refresh_failures > 0:  # backoff: only at the scheduled retry
            if nxt is not None and now >= nxt:
                due.append(aid)
            elif status == "active" and exp is not None and now >= exp:
                failing.append(aid)
            continue
        issued = cred.issued_at.timestamp() if cred.issued_at else None
        last_use = max(await _last_use_ms(deps, aid) / 1000, cred.last_used_at.timestamp() if cred.last_used_at else 0)
        off_since = None if owner_status in ("active", None) else (suspended_at.timestamp() if suspended_at else now)
        keepalive = nxt if schedule.keepalive_allowed(now, off_since) else None
        used = issued is not None and last_use > issued
        if schedule.is_due(now, issued_at=issued, expires_at=exp, used_since_refresh=used, keepalive_at=keepalive):
            due.append(aid)
    return due, failing


async def _mark_failing(deps: Deps, aid: uuid.UUID) -> None:
    async with deps.sessions() as s, s.begin():
        cred = await s.get(AccountCredential, aid, with_for_update=True)
        a = await s.get(Account, aid)
        if cred is not None and a is not None:
            await refresh.evaluate_failing(deps, s, a, cred, deps.now())
            await s.flush()
            await store.mirror(deps.redis, a, cred)


async def tick(deps: Deps) -> None:
    due, failing = await _due(deps)
    if due:
        await asyncio.gather(*(refresh.refresh_account(deps, aid) for aid in due))
    for aid in failing:
        await _mark_failing(deps, aid)
    await refresh.push_unsynced_due(deps)
    await disconnect.retry_due(deps)
    await quota.poll_due(deps)
    await quota.usage_flips(deps)
    await allowlist.check_due(deps)
    await plans.backfill_due(deps)
    last = float(_state.get("expiry_checked", 0.0))  # type: ignore[arg-type]
    if deps.now() - last >= EXPIRY_CHECK_S:
        _state["expiry_checked"] = deps.now()
        async with deps.sessions() as s:
            ids = list((await s.execute(select(AccountCredential.account_id))).scalars())
        for aid in ids:
            await refresh.check_expiry(deps, aid)


async def _loop(deps: Deps) -> None:
    while True:
        try:
            await tick(deps)
        except Exception:
            log.exception("accounts tick failed")
        await asyncio.sleep(TICK_S)


async def start() -> None:
    deps = service_mod.get()
    async with deps.sessions() as s, s.begin():
        await definitions.sync_to_db(s)
    await recover(deps)
    signals.register()
    _state["task"] = asyncio.get_running_loop().create_task(_loop(deps))


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
