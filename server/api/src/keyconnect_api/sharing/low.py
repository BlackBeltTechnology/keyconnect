"""The queue's percentages (share-requests "The queue lists the spare tokens' accounts", "The queue reports running
low"): what each item before the spare tokens has left for the caller, the spare tokens' accounts with the room the
group has on them, and the running low rule over both the queue route and the sweeper (`queue.low` / `queue.out`,
once per window and reset). Usage comes from redis-kc through the routing strategy's own view (`state.load`), so the
numbers match what routing decides.
"""

import logging
import time
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin import quota as q
from keyconnect_plugin import routing, state
from keyconnect_plugin.events import AppEventType
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, Gift, Group, User
from ..identity import store as identity_store
from . import notify, queue, rules, store

log = logging.getLogger("keyconnect.sharing")


async def _snapshot(
    session: AsyncSession, r: aioredis.Redis, user_id: str, group_id: str, now_ms: int
) -> routing.Snapshot:
    gift_accounts = select(Gift.account_id).where(Gift.receiver_id == user_id, Gift.status != "ended")
    q_ = select(Account.deployment_id).where(
        (Account.group_id == group_id) | Account.id.in_(gift_accounts), Account.deployment_id.is_not(None)
    )
    deps = {d for d in (await session.execute(q_)).scalars() if d}
    return await state.load(r, state.Caller(user_id, group_id, "one"), "", deps, "", "", now_ms)


def _per_window(a: q.Account, now_ms: int, f: Any) -> rules.Left:
    if q.usage_unknown(a, now_ms):
        return rules.Left(None, None, None)
    v, w = min(((max(0.0, f(w)), w) for w in a.windows), key=lambda x: x[0])
    return rules.Left(round(v, 1), w.name, w.reset_ms or None)


def item_left(item: str, snap: routing.Snapshot, now_ms: int) -> rules.Left:
    """What an own or gift item has left for the caller now (percent of the account, dollars as percent of its
    weekly budget); a stopped account has 0; concurrency plans and unknown usage give None."""
    kind, _, ref = item.partition(":")
    gift = None
    if kind == "own":
        a = snap.accounts.get(ref)
    else:
        found = routing._gift(snap, ref)
        a, gift = found if found else (None, None)
    if a is None or a.plan in q.CONCURRENCY_PLANS:
        return rules.Left(None, None, None)
    if q.unroutable_reason(a, now_ms) not in (None, "token_expired", "cooldown"):
        return rules.Left(0.0, None, None)
    held = q.held(a)
    if a.plan in q.DOLLAR_PLANS:
        if not a.weekly_budget_usd:
            return rules.Left(None, None, None)
        usd = a.weekly_budget_usd - a.spend_7d - held
        if gift is not None:
            usd = min(usd, q.gift_left(a, gift, None))
        return rules.Left(round(max(0.0, usd) / a.weekly_budget_usd * 100, 1), "7d", None)
    if gift is None:
        return _per_window(a, now_ms, lambda w: 100.0 - w.used_pct - held)
    g = gift
    return _per_window(a, now_ms, lambda w: min(100.0 - w.used_pct - held, q.gift_left(a, g, w.name)))


def spare_left(a: q.Account | None, now_ms: int) -> float | None:
    """The room the group has on the account now: its level minus usage minus unused gifts, at least 0."""
    if a is None or a.plan in q.CONCURRENCY_PLANS or q.usage_unknown(a, now_ms):
        return None
    return round(max(0.0, q.spare_headroom(a, now_ms)), 1)


async def spare(
    session: AsyncSession, snap: routing.Snapshot, user_id: str, group_id: str, now_ms: int
) -> list[dict[str, Any]]:
    """Other members' accounts the group's spare tokens may use, most room first, signed-out ones last."""
    rows = (
        await session.execute(
            select(Account)
            .where(
                Account.group_id == group_id,
                Account.owner_id != user_id,
                Account.sharing_enabled.is_(True),
                Account.status.in_(("active", "needs_login")),
            )
            .order_by(Account.connected_at, Account.id)
        )
    ).scalars()
    # personal accounts only (`owner_id != user_id` is never true for a group account's NULL owner)
    accounts = [
        (a, a.owner_id)
        for a in rows
        if a.owner_id is not None and await store.group_of(session, a.owner_id) == group_id
    ]
    people = await store.people(session, {owner for _, owner in accounts})
    out: list[dict[str, Any]] = []
    for a, owner in accounts:
        signed_out = a.status == "needs_login"
        out.append(
            {
                "account_id": a.id,
                "label": a.label,
                "provider_name": await store.provider_name(session, a),
                "owner": people[owner],
                "left_pct": None if signed_out else spare_left(snap.accounts.get(str(a.id)), now_ms),
                "needs_sign_in": signed_out,
            }
        )
    out.sort(key=lambda x: (bool(x["needs_sign_in"]), -float(x["left_pct"] if x["left_pct"] is not None else -1)))
    return out


async def queue_extras(
    session: AsyncSession, r: aioredis.Redis, user_id: str, group_id: str, now_ms: int
) -> dict[str, Any]:
    """`spare` (the spare tokens' accounts) and `low` (running low or out, else None) for the queue route."""
    items = await queue.ensure(session, user_id)
    snap = await _snapshot(session, r, user_id, group_id, now_ms)
    before = [item_left(i, snap, now_ms) for i in items if i != rules.SPARE]
    return {"spare": await spare(session, snap, user_id, group_id, now_ms), "low": rules.running_low(before)}


async def check(session: AsyncSession, r: aioredis.Redis, now_ms: int) -> int:
    """Sweeper: `queue.low` / `queue.out` once per window and reset for people with "Running low" on (default)."""
    started = time.monotonic()
    users = (
        await session.execute(
            select(User, identity_store.home_of())
            .where(
                User.status == "active",
                identity_store.home_of().is_not(None),
                User.id.in_(select(Gift.receiver_id).where(Gift.status != "ended"))
                | User.id.in_(select(Account.owner_id).where(Account.status != "disconnected")),
            )
            .order_by(User.id)
        )
    ).all()
    n = 0
    for u, home in list(users):
        if not (u.notification_prefs or {}).get("running_low", True) or not home:
            continue
        # read-only (no user row lock across the whole sweep): the stored order brought in line in memory
        items = rules.normalize_queue(await queue.stored(session, u.id), *await queue.current_sources(session, u.id))
        snap = await _snapshot(session, r, u.id, home, now_ms)
        hit = rules.running_low([item_left(i, snap, now_ms) for i in items if i != rules.SPARE])
        if hit is None:
            continue
        group = await session.get(Group, home)
        hit["group_name"] = group.name if group else None  # "Ask someone in <group>?"
        type_ = AppEventType.QUEUE_LOW if hit["kind"] == "low" else AppEventType.QUEUE_OUT
        key = f"{hit['kind']}:{u.id}:{hit['window']}:{hit['reset_ms']}"
        if await notify.emit(session, u.id, type_, hit, dedupe_key=key):
            n += 1
    log.debug("running low check: %d events, %.0f ms", n, (time.monotonic() - started) * 1000)
    return n
