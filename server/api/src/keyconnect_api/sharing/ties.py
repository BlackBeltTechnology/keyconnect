"""Ending sharing ties: frozen `end_ties` (identity group change, docs/architecture.md s. 3) and
`account_gone` (account disconnected or removed: its gifts end, its open asks close).

Both run inside the caller's transaction; notifications and the redis-kc mirror follow its commit.
"""

import uuid

from keyconnect_plugin.ledger import keys
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, ApiKey, Gift, Membership
from . import asks, gifts, hooks, queue, service, store


async def end_ties(session: AsyncSession, user_id: str, reason: str) -> None:
    """Group change, disabled user, no group or several, group deleted: every gift the user gives or
    receives ends, the user's asks and asks to the user's accounts close, the queue and pins are cleared."""
    now = service.now_dt()
    q = (
        select(Gift)
        .where(Gift.status != "ended", (Gift.giver_id == user_id) | (Gift.receiver_id == user_id))
        .with_for_update()
    )
    for g in list((await session.execute(q)).scalars()):
        await gifts.end(session, g, "group_change", now, actor="system", source=f"identity:{reason}")
    await asks.close_for_user(session, user_id, "group_change", now)
    await queue.clear(session, user_id)
    hashes = list((await session.execute(select(ApiKey.token_hash).where(ApiKey.user_id == user_id))).scalars())
    if hashes:

        async def unpin() -> None:
            await clear_pins(hashes)

        hooks.after_commit(session, unpin, key=("unpin", user_id))


async def end_ties_with(session: AsyncSession, user_id: str, group_id: str) -> None:
    """An ask-only link ended (the user left `group_id`, identity): gifts and open asks between the user and that
    group's members end, unless the two are still linked the other way or share a home group."""
    now = service.now_dt()
    q = select(Membership.user_id).where(
        Membership.group_id == group_id, Membership.kind == "home", Membership.user_id != user_id
    )
    for other in list((await session.execute(q)).scalars()):
        if await store.group_of(session, other) == await store.group_of(session, user_id):
            continue
        if await store.linked(session, user_id, other):
            continue
        gq = (
            select(Gift)
            .where(
                Gift.status != "ended",
                ((Gift.giver_id == user_id) & (Gift.receiver_id == other))
                | ((Gift.giver_id == other) & (Gift.receiver_id == user_id)),
            )
            .with_for_update()
        )
        for g in list((await session.execute(gq)).scalars()):
            await gifts.end(session, g, "group_change", now, actor="system", source="identity:ask_only_link")
        await asks.close_between(session, user_id, other, "group_change", now)


async def clear_pins(key_hashes: list[str]) -> int:
    """Drop every pinned conversation of these API keys (`kc:pin:<hash>:*`) through `Ledger.unpin`."""
    d = service.get()
    n = 0
    for h in key_hashes:
        async for key in d.redis.scan_iter(match=keys.pin(key_hash=h, conv_hash="*"), count=500):
            k = key.decode() if isinstance(key, bytes) else key
            account = await d.redis.hget(k, "account_id")
            conv = k.rsplit(":", 1)[1]
            if account:
                n += int(await d.ledger().unpin(h, conv, account.decode() if isinstance(account, bytes) else account))
    return n


async def account_gone(session: AsyncSession, account_id: uuid.UUID, reason: str = "account_removed") -> None:
    """Disconnect / removal (call with the account row locked and its new status set): gifts end, open asks
    close, the owner's queue drops it. Approvals lock
    the same row, so a yes racing a disconnect either fails or its gift ends here."""
    now = service.now_dt()
    q = select(Gift).where(Gift.account_id == account_id, Gift.status != "ended").with_for_update()
    for g in list((await session.execute(q)).scalars()):
        await gifts.end(session, g, reason, now, actor="system", source="accounts")
    await asks.close_for_account(session, account_id, "account_disconnected", now)
    a = await session.get(Account, account_id)
    if a is not None and a.owner_id is not None:  # a group account (D24) is in nobody's queue
        await queue.ensure(session, a.owner_id)
