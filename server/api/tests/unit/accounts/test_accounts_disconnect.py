"""Disconnect: unroutable at once, gifts end, asks close, queues drop it, deployment delete with backoff,
credentials only after the delete (L1 logic of 6.30, 6.49, 6.51)."""

import asyncio
from datetime import timedelta
from decimal import Decimal

import pytest
from keyconnect_api.accounts import disconnect, logins
from keyconnect_api.db.models import Account, AccountCredential, AppEventRow, Ask, Gift, QueueItem
from keyconnect_api.errors import KeyConnectError
from keyconnect_api.sharing import hooks, mirror
from keyconnect_plugin.ledger import keys
from sqlalchemy import select


async def _setup(deps):
    a = await logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": "zai-key-1"}, None, None)
    async with deps.sessions() as s, s.begin():
        g = Gift(group_id="g-platform", account_id=a.id, giver_id="ben", receiver_id="priya", amount=15, unit="pct")
        s.add(g)
        await s.flush()
        s.add(
            Ask(
                group_id="g-platform",
                account_id=a.id,
                asker_id="priya",
                owner_id="ben",
                amount=Decimal(10),
                unit="pct",
                duration="1w",
                expires_at=deps.now_dt() + timedelta(days=7),
            )
        )
        s.add_all(
            [
                QueueItem(user_id="ben", position=0, kind="own", account_id=a.id),
                QueueItem(user_id="priya", position=0, kind="gift", gift_id=g.id),
                QueueItem(user_id="priya", position=1, kind="spare"),
            ]
        )
    return a


async def _state(deps, aid):
    async with deps.sessions() as s:
        a = await s.get(Account, aid)
        cred = await s.get(AccountCredential, aid)
        gift = (await s.execute(select(Gift))).scalar_one()
        ask = (await s.execute(select(Ask))).scalar_one()
        queue = [(q.user_id, q.kind) for q in (await s.execute(select(QueueItem))).scalars()]
    return a, cred, gift, ask, queue


async def test_disconnect_ends_ties_then_deletes_deployment_then_credentials(deps, fake_litellm):
    a = await _setup(deps)
    assert await deps.redis.exists(keys.account(account_id=str(a.id)))
    await disconnect.disconnect(deps, "ben", a.id)
    acc, cred, gift, ask, queue = await _state(deps, a.id)
    assert acc.status == "disconnected" and cred is None
    assert gift.status == "ended" and gift.end_reason == "account_removed" and gift.ended_at is not None
    assert ask.status == "closed" and ask.close_reason == "account_disconnected"
    assert sorted(queue) == [("ben", "spare"), ("priya", "spare")]
    assert not await deps.redis.exists(keys.account(account_id=str(a.id)))
    assert not await deps.redis.sismember(keys.group_accounts(group_id="g-platform"), str(a.id))
    assert fake_litellm.paths()[-1] == "/model/delete" and acc.deployment_id not in fake_litellm.deployments
    assert await disconnect.pending(deps) == []


async def test_disconnect_goes_through_sharing_account_gone(deps, fake_litellm):
    """8.41 needs the sharing path: receiver/asker are told (gift.ended, ask.closed) and the redis queues
    are re-mirrored after the commit."""
    a = await _setup(deps)
    async with deps.sessions() as s, s.begin():
        gift_id = (await s.execute(select(Gift.id))).scalar_one()
        await mirror.everything(s)
    await hooks.drain()
    assert await deps.redis.exists(keys.gift(gift_id=str(gift_id)))
    await disconnect.disconnect(deps, "ben", a.id)
    await hooks.drain()
    async with deps.sessions() as s:
        events = {(e.user_id, e.type) for e in (await s.execute(select(AppEventRow))).scalars()}
    assert ("priya", "gift.ended") in events and ("priya", "ask.closed") in events
    assert not await deps.redis.exists(keys.gift(gift_id=str(gift_id)))


async def test_failed_delete_keeps_tokens_listed_and_retries_with_backoff(deps, fake_litellm, clock):
    a = await _setup(deps)
    fake_litellm.fail["/model/delete"] = [500, 500, 500]
    t0 = clock.t
    await disconnect.disconnect(deps, "ben", a.id)
    acc, cred, gift, ask, _ = await _state(deps, a.id)
    assert acc.status == "disconnected" and cred is not None  # tokens kept, account still listed
    assert gift.status == "ended" and ask.status == "closed"
    assert not await deps.redis.exists(keys.account(account_id=str(a.id)))  # unroutable from t0
    assert await disconnect.pending(deps) == [a.id]

    attempts = []
    for _ in range(4 * 60):  # tick every second for 4 minutes
        clock.advance(1)
        if await disconnect.retry_due(deps):
            attempts.append(clock.t - t0)
    deletes = [p for p in fake_litellm.paths() if p == "/model/delete"]
    assert len(deletes) == 4
    assert attempts[-1] == 210  # retries at t0+30, +90, +210; the last one succeeds
    _, cred, *_ = await _state(deps, a.id)
    assert cred is None and await disconnect.pending(deps) == []


async def test_replicas_that_see_the_same_due_delete_try_it_once(deps, fake_litellm, clock):
    """Every api replica ticks: the second one waits for the row, then finds the retry already done and rescheduled."""
    a = await _setup(deps)
    fake_litellm.fail["/model/delete"] = [500, 500, 500]
    await disconnect.disconnect(deps, "ben", a.id)
    clock.advance(31)
    await asyncio.gather(*(disconnect.retry_due(deps) for _ in range(3)))
    assert len([p for p in fake_litellm.paths() if p == "/model/delete"]) == 2
    _, cred, *_ = await _state(deps, a.id)
    assert cred.refresh_failures == 2


async def test_only_owner_and_only_once(deps):
    a = await _setup(deps)
    with pytest.raises(KeyConnectError) as e:
        await disconnect.disconnect(deps, "priya", a.id)
    assert e.value.status == 404
    await disconnect.disconnect(deps, "ben", a.id)
    with pytest.raises(KeyConnectError) as e:
        await disconnect.disconnect(deps, "ben", a.id)
    assert e.value.status == 404
