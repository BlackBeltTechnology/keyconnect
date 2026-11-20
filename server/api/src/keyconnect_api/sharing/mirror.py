"""redis-kc mirror of sharing state (`kc:gift:*`, `kc:acct:*:gifts`, `kc:queue:*`, the account hash's
sharing fields), written with WP-gateway's `Ledger.mirror_apply` (atomic batch, bumps the mirror version).

Writers call `mark(session, ...)` inside their transaction; after the commit the touched objects are read
again and re-mirrored, so the mirror always follows committed rows. `everything()` rebuilds it all
(service start, sweeper).
"""

import uuid
from collections.abc import Iterable
from typing import Any

from keyconnect_plugin.ledger import keys
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, Gift, QueueItem
from . import hooks, service

Op = list[Any]


async def _lock(session: AsyncSession) -> None:
    """One mirror writer at a time across api replicas, until the session's transaction ends: a write reads the
    rows and applies them under the lock, so a write that read older rows can never land after a later commit's
    write (a Yes racing a disconnect would otherwise bring an ended gift back)."""
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('kc:sharing-mirror'))"))


def _ms(t: Any) -> int:
    return int(t.timestamp() * 1000) if t else 0


def gift_ops(g: Gift) -> list[Op]:
    key = keys.gift(gift_id=str(g.id))
    if g.status == "ended":
        return [["DEL", key]]
    fields = {
        "account_id": str(g.account_id),
        "giver": g.giver_id,
        "receiver": g.receiver_id,
        "amount": str(g.amount),
        "unit": g.unit,
        "status": g.status,
        "ends_ms": _ms(g.ends_at),
        "approved_ms": _ms(g.approved_at),
    }
    return [["DEL", key], ["HSET", key, *[x for kv in fields.items() for x in kv]]]


async def account_ops(session: AsyncSession, account_id: uuid.UUID) -> list[Op]:
    a = await session.get(Account, account_id)
    gk = keys.account_gifts(account_id=str(account_id))
    live = (
        await session.execute(select(Gift.id).where(Gift.account_id == account_id, Gift.status != "ended"))
    ).scalars()
    ops: list[Op] = [["DEL", gk]]
    ids = [str(i) for i in live]
    if ids:
        ops.append(["SADD", gk, *ids])
    if a is not None and a.status != "disconnected":
        ops.append(
            [
                "HSET",
                keys.account(account_id=str(account_id)),
                "sharing",
                "1" if a.sharing_enabled else "0",
                "limit_pct",
                "" if a.limit_pct is None else str(a.limit_pct),
                "leftovers",
                "1" if a.leftovers_enabled else "0",
            ]
        )
    return ops


async def queue_ops(session: AsyncSession, user_id: str) -> list[Op]:
    rows = (
        await session.execute(select(QueueItem).where(QueueItem.user_id == user_id).order_by(QueueItem.position))
    ).scalars()
    items = [item_str(r) for r in rows]
    key = keys.queue(user_id=user_id)
    return [["DEL", key], ["RPUSH", key, *items]] if items else [["DEL", key]]


def item_str(r: QueueItem) -> str:
    if r.kind == "own":
        return f"own:{r.account_id}"
    if r.kind == "gift":
        return f"gift:{r.gift_id}"
    return "spare"


async def write(
    session: AsyncSession,
    gifts: Iterable[uuid.UUID] = (),
    accounts: Iterable[uuid.UUID] = (),
    users: Iterable[str] = (),
) -> None:
    ops: list[Op] = []
    for gid in dict.fromkeys(gifts):
        g = await session.get(Gift, gid)
        ops += gift_ops(g) if g is not None else [["DEL", keys.gift(gift_id=str(gid))]]
    for aid in dict.fromkeys(accounts):
        ops += await account_ops(session, aid)
    for uid in dict.fromkeys(users):
        ops += await queue_ops(session, uid)
    if ops:
        await service.get().ledger().mirror_apply(ops)


async def sync(
    gifts: Iterable[uuid.UUID] = (),
    accounts: Iterable[uuid.UUID] = (),
    users: Iterable[str] = (),
) -> None:
    """Re-mirror these objects from committed rows, serialized with every other mirror writer."""
    async with service.get().sessions() as s, s.begin():
        await _lock(s)
        await write(s, gifts, accounts, users)


def mark(
    session: AsyncSession,
    gifts: Iterable[uuid.UUID] = (),
    accounts: Iterable[uuid.UUID] = (),
    users: Iterable[str] = (),
) -> None:
    """Re-mirror these objects after the session commits (accumulates within one transaction)."""
    fresh: dict[str, set[Any]] = {"g": set(), "a": set(), "u": set()}

    async def run() -> None:
        await sync(fresh["g"], fresh["a"], fresh["u"])

    info = session.sync_session.info
    if hooks.after_commit(session, run, key="sharing-mirror"):
        info["kc_sharing_mirror"] = fresh
    cur = info["kc_sharing_mirror"]
    cur["g"].update(gifts)
    cur["a"].update(accounts)
    cur["u"].update(users)


async def everything(session: AsyncSession) -> int:
    """Full rebuild of the sharing mirror from Postgres; returns the number of ops applied."""
    await _lock(session)
    gifts = list((await session.execute(select(Gift).where(Gift.status != "ended"))).scalars())
    accounts = (await session.execute(select(Account.id).where(Account.status != "disconnected"))).scalars()
    users = (await session.execute(select(QueueItem.user_id).distinct())).scalars()
    ops: list[Op] = [op for g in gifts for op in gift_ops(g)]
    for aid in list(accounts):
        ops += await account_ops(session, aid)
    for uid in list(users):
        ops += await queue_ops(session, uid)
    if ops:
        await service.get().ledger().mirror_apply(ops)
    return len(ops)
