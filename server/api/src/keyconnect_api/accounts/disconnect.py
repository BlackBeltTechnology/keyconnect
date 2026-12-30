"""Disconnect an account (subscription-accounts "Disconnect an account").

At once, in one transaction: status `disconnected` (the redis-kc mirror drops it, so the strategy stops
routing to it), then `sharing.account_gone` with the row still locked (gifts end, asks close, queues and
their redis mirror follow; approvals lock the same row, so a racing yes never leaves a live gift). Then
LiteLLM `/model/delete`; only after it succeeds are the stored credentials deleted. A failed delete keeps
the credential row (the account stays listed as "removed") and is retried 30 s doubling to 15 min. The
retry state lives on the credential row: `refresh_failures` counts failed deletes and `next_refresh_at`
is the next attempt (refresh never runs on a disconnected account).
"""

import logging
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import select

from .. import audit, sharing
from ..db.models import Account, AccountCredential
from ..litellm_admin.client import LiteLLMError
from . import deployments, schedule, scope, store
from .service import Deps

log = logging.getLogger(__name__)


async def disconnect(deps: Deps, user_id: "str | scope.Actor", account_id: uuid.UUID) -> None:
    """The owner, or for a group account the group's admins and realm admins (`scope.check_account`)."""
    now = deps.now_dt()
    who = scope.actor(user_id)
    user_id = who.user_id
    async with deps.sessions() as s, s.begin():
        a = scope.check_account(who, await store.load(s, account_id, lock=True), gone=store.GONE)
        a.status, a.updated_at = "disconnected", now
        await sharing.account_gone(s, account_id)
        audit.record(
            s,
            actor=user_id,
            action="account.disconnect",
            source=who.source,
            object_type="account",
            object_id=str(account_id),
            group_id=a.group_id,
        )
    await store.mirror(deps.redis, a, None)
    await _delete(deps, account_id)


async def _delete(deps: Deps, account_id: uuid.UUID, *, retry: bool = False) -> bool:
    """One `/model/delete` attempt; on success the credentials go, else the next attempt is scheduled. A `retry` that
    another api replica made while this one waited for the row is not made again."""
    async with deps.sessions() as s, s.begin():
        a = await s.get(Account, account_id)
        cred = await s.get(AccountCredential, account_id, with_for_update=True)
        if a is None or cred is None:
            return True
        if retry and cred.next_refresh_at is not None and cred.next_refresh_at > deps.now_dt():
            return False
        try:
            if a.deployment_id:
                await deployments.delete(s, deps.litellm, a.deployment_id)
        except (LiteLLMError, httpx.HTTPError) as e:
            cred.refresh_failures += 1
            cred.last_error = "delete_failed"
            cred.next_refresh_at = deps.now_dt() + timedelta(seconds=schedule.backoff_s(cred.refresh_failures))
            log.warning("deployment delete failed for %s (attempt %d): %s", account_id, cred.refresh_failures, e)
            return False
        await s.delete(cred)
    return True


async def pending(deps: Deps) -> list[uuid.UUID]:
    """Disconnected accounts whose deployment delete has not succeeded yet."""
    async with deps.sessions() as s:
        q = select(Account.id).join(AccountCredential).where(Account.status == "disconnected")
        return list((await s.execute(q)).scalars())


async def retry_due(deps: Deps) -> int:
    """Retries every due delete; returns the number of attempts."""
    async with deps.sessions() as s:
        q = (
            select(Account.id)
            .join(AccountCredential)
            .where(Account.status == "disconnected", AccountCredential.next_refresh_at <= deps.now_dt())
        )
        due = list((await s.execute(q)).scalars())
    for aid in due:
        await _delete(deps, aid, retry=True)
    return len(due)
