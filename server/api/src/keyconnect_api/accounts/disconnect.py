"""Disconnect an account (subscription-accounts "Disconnect an account").

At once, in one transaction: status `disconnected` (the redis-kc mirror drops it, so the strategy stops
routing to it), gifts given from it end, open asks for it close, queue items for it and its gifts go. Then
LiteLLM `/model/delete`; only after it succeeds are the stored credentials deleted. A failed delete keeps
the credential row (the account stays listed as "removed") and is retried 30 s doubling to 15 min. The
retry state lives on the credential row: `refresh_failures` counts failed deletes and `next_refresh_at`
is the next attempt (refresh never runs on a disconnected account).
"""

import logging
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import delete, select, update

from .. import audit
from ..db.models import Account, AccountCredential, Ask, Gift, QueueItem
from ..errors import Code, KeyConnectError
from ..litellm_admin.client import LiteLLMError
from . import deployments, schedule, store
from .service import Deps

log = logging.getLogger(__name__)
REASON = "account_disconnected"


async def disconnect(deps: Deps, user_id: str, account_id: uuid.UUID) -> None:
    now = deps.now_dt()
    async with deps.sessions() as s, s.begin():
        a = await store.load(s, account_id, lock=True)
        if a is None or a.owner_id != user_id or a.status in store.GONE:
            raise KeyConnectError(404, Code.NOT_FOUND, "Account not found")
        a.status, a.updated_at = "disconnected", now
        gifts = (
            (
                await s.execute(
                    update(Gift)
                    .where(Gift.account_id == account_id, Gift.status != "ended")
                    .values(status="ended", end_reason=REASON, ended_at=now)
                    .returning(Gift.id)
                )
            )
            .scalars()
            .all()
        )
        await s.execute(
            update(Ask)
            .where(Ask.account_id == account_id, Ask.status == "open")
            .values(status="closed", close_reason=REASON)
        )
        await s.execute(delete(QueueItem).where((QueueItem.account_id == account_id) | QueueItem.gift_id.in_(gifts)))
        audit.record(
            s,
            actor=user_id,
            action="account.disconnect",
            source="app",
            object_type="account",
            object_id=str(account_id),
            group_id=a.group_id,
        )
    await store.mirror(deps.redis, a, None)
    await _delete(deps, account_id)


async def _delete(deps: Deps, account_id: uuid.UUID) -> bool:
    """One `/model/delete` attempt; on success the credentials go, else the next attempt is scheduled."""
    async with deps.sessions() as s, s.begin():
        a = await s.get(Account, account_id)
        cred = await s.get(AccountCredential, account_id, with_for_update=True)
        if a is None or cred is None:
            return True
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
        await _delete(deps, aid)
    return len(due)
