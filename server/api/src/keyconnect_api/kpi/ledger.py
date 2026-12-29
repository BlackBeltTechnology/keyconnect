"""Ledger reads for the Accounts and Performance tabs (usage-kpis "Account quota KPIs", "Model insight ... remaining
quota"). Window usage, attribution, spend and room come from redis-kc only; quota rules from `keyconnect_plugin.quota`.

Window split: the attribution hash of the window's current reset holds KeyConnect's per-request estimates
(`own`, `gift:<id>`, `spare:<user>`). Header H, estimates E: E <= H leaves H - E "outside KeyConnect"; E > H
scales every part by H / E (outside 0). A stale snapshot (quota freshness bound) is "usage unknown": no percent.
"""

from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin import quota as q
from keyconnect_plugin import state
from keyconnect_plugin.ledger import keys

from .buckets import iso


def split(used_pct: float, own: float, gifts: float, group: float) -> dict[str, float]:
    total = own + gifts + group
    if total <= used_pct or total <= 0:
        return {"owner_pct": own, "gifts_pct": gifts, "group_pct": group, "outside_pct": max(0.0, used_pct - total)}
    f = used_pct / total
    return {"owner_pct": own * f, "gifts_pct": gifts * f, "group_pct": group * f, "outside_pct": 0.0}


def window_view(name: str, wh: dict[str, str], attr: dict[str, str], now_ms: int) -> dict[str, Any]:
    w = q.Window(
        name, state._f(wh, "used_pct"), state._i(wh, "reset_ms"), state._i(wh, "observed_ms"), state._i(wh, "length_s")
    )
    reset_at = iso(w.reset_ms / 1000) if w.reset_ms else None
    if q.stale(w, now_ms):
        return {
            "window": name,
            "used_pct": None,
            "reset_at": reset_at,
            "owner_pct": 0.0,
            "gifts_pct": 0.0,
            "group_pct": 0.0,
            "outside_pct": 0.0,
        }
    own = gifts = group = 0.0
    for k, v in attr.items():
        if k == "own":
            own += float(v)
        elif k.startswith("gift:"):
            gifts += float(v)
        elif k.startswith(("spare:", "shared:")):  # others: the group's people, or every group on a shared sign-in
            group += float(v)
    return {"window": name, "used_pct": w.used_pct, "reset_at": reset_at, **split(w.used_pct, own, gifts, group)}


async def accounts(r: aioredis.Redis, ids: list[str], now_ms: int) -> dict[str, dict[str, Any]]:
    """Per account: `windows` (views, sorted by length) and `spend_7d` (rolling 7 days, USD)."""
    p = r.pipeline(transaction=False)
    for a in ids:
        p.smembers(keys.account_windows(account_id=a))
        p.zrangebyscore(keys.spend(account_id=a), now_ms - q.WEEK_MS + 1, "+inf")
    res = await p.execute()
    names = {a: sorted(res[2 * i]) for i, a in enumerate(ids)}
    spend = {a: sum(float(m.rsplit("|", 1)[1]) for m in res[2 * i + 1]) for i, a in enumerate(ids)}
    plan = [(a, w) for a in ids for w in names[a]]
    p = r.pipeline(transaction=False)
    for a, w in plan:
        p.hgetall(keys.window(account_id=a, window=w))
    heads = dict(zip(plan, await p.execute(), strict=True)) if plan else {}
    live = [(a, w) for a, w in plan if heads[(a, w)]]
    p = r.pipeline(transaction=False)
    for a, w in live:
        p.hgetall(keys.attribution(account_id=a, window=w, reset_ms=heads[(a, w)].get("reset_ms", "0")))
    attrs = dict(zip(live, await p.execute(), strict=True)) if live else {}
    out: dict[str, dict[str, Any]] = {}
    for a in ids:
        views = [window_view(w, heads[(a, w)], attrs[(a, w)], now_ms) for w in names[a] if heads[(a, w)]]
        views.sort(key=lambda v: state._i(heads[(a, v["window"])], "length_s"))
        out[a] = {"windows": views, "spend_7d": spend[a]}
    return out


def month_start(now: float) -> datetime:
    d = datetime.fromtimestamp(now, UTC)
    return datetime(d.year, d.month, 1, tzinfo=UTC)


# ---------------------------------------------------------------------------------------------- room
def room(a: q.Account, caller: str, now_ms: int) -> float:
    """The caller's room on the account now, in its unit (pct of the tightest window, usd of the 7-day budget,
    slots); 0 when the account cannot serve the caller."""
    if q.unroutable_reason(a, now_ms):
        return 0.0
    if a.plan in q.CONCURRENCY_PLANS:
        if caller == a.owner:
            return float(max(0, a.parallel_limit - sum(a.inflight.values())))
        if not a.sharing:
            return 0.0
        slots = q.concurrency_slots(a.parallel_limit, q.spare_people(a, caller, now_ms), a.inflight.get(a.owner, 0))
        return float(max(0, slots - a.inflight.get(caller, 0)))
    held = q.held(a)
    if a.plan in q.DOLLAR_PLANS:
        total = a.weekly_budget_usd - a.spend_7d - held
        if caller != a.owner:
            gifts = sum(q.gift_left(a, g, None) for g in a.gifts if g.receiver == caller and g.live(now_ms))
            spare = q.spare_allowance(a, caller, now_ms)[""] if a.sharing else 0.0
            total = min(total, gifts + spare)
        return max(0.0, total)
    if not a.windows:
        return 0.0
    if caller != a.owner and q.usage_unknown(a, now_ms):
        return 0.0
    allowance = q.spare_allowance(a, caller, now_ms) if a.sharing and caller != a.owner else {}
    vals = []
    for w in a.windows:
        v = 100.0 - w.used_pct - held
        if caller != a.owner:
            gifts = sum(q.gift_left(a, g, w.name) for g in a.gifts if g.receiver == caller and g.live(now_ms))
            v = min(v, gifts + allowance.get(w.name, 0.0))
        vals.append(v)
    return max(0.0, min(vals))


def may_use(a: q.Account, caller: str, now_ms: int) -> bool:
    return caller == a.owner or a.sharing or any(g.receiver == caller and g.live(now_ms) for g in a.gifts)


async def rooms(
    r: aioredis.Redis, user_id: str, group_id: str, deployments: set[str], labels: dict[str, str], now_ms: int
) -> dict[str, list[dict[str, Any]]]:
    """Model -> one room figure per group account the caller may use that serves it."""
    snap = await state.load(r, state.Caller(user_id, group_id, "one"), "", deployments, "", "", now_ms)
    out: dict[str, list[dict[str, Any]]] = {}
    for a in sorted(snap.accounts.values(), key=lambda x: x.account_id):
        if not may_use(a, user_id, now_ms):
            continue
        fig = {
            "account_id": a.account_id,
            "label": labels.get(a.account_id, ""),
            "room": room(a, user_id, now_ms),
            "unit": a.unit,
        }
        for m in a.models:
            out.setdefault(m, []).append(fig)
    return out
