"""KPI computations over `request_events` (+ ledger and accounts where the tab needs them). WP-kpi.

Every function returns a dict shaped like its `routes/kpi.py` response model. Formulas (scenario-gap answers
G44-G48): cache share = cache_read / (input + cache_read) tokens; cache hit rate = share of requests with
cache_read > 0; a zero denominator gives null; output speed = output / (latency - TTFT) when streamed, output /
latency otherwise; "used from others" = share of list-price cost served by other people's accounts (sources
gift and spare). Percentiles are `percentile_cont` (linear interpolation). Latency, TTFT and speed use
successful requests only. Series are empty lists when the range holds no request (usage-kpis "Empty results").
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.ledger import keys
from sqlalchemy import ColumnElement, Integer, and_, case, false, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, RequestEventRow, User
from .buckets import Window, iso

T = RequestEventRow.__table__.c
RETRY_ENABLED = True  # retry spike 2.2 passed (`num_retries: 1`); False hides the failover count (None)
TOP_N = 10
SUCCESS = "success"


@dataclass(frozen=True)
class Scope:
    kind: str  # me|group|all
    user_id: str
    group_id: str | None = None  # group scope: the group; all scope: optional filter
    empty: bool = False  # admin without a group on me/group: no data, "You have no group"

    def rows(self) -> list[ColumnElement[bool]]:
        if self.empty:
            return [false()]
        if self.kind == "me":
            return [T.user_id == self.user_id]
        return [T.group_id == self.group_id] if self.group_id else []

    def accounts(self) -> list[ColumnElement[bool]]:
        if self.empty:
            return [false()]
        if self.kind == "me":
            return [Account.owner_id == self.user_id]
        return [Account.group_id == self.group_id] if self.group_id else []


def _dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def _in(w: Window, scope: Scope) -> list[ColumnElement[bool]]:
    return [*scope.rows(), T.ts >= _dt(w.start), T.ts < _dt(w.end)]


def _idx(w: Window) -> Any:
    return func.floor((func.extract("epoch", T.ts) - w.first) / w.bucket_s).cast(Integer).label("idx")


def _pct(q: float, col: Any) -> Any:
    return func.percentile_cont(q).within_group(col.asc())


def _ratio(num: float | int | None, den: float | int | None) -> float | None:
    return None if not den else float(num or 0) / float(den)


def _f(v: Any) -> float | None:
    return None if v is None else float(v)


_ok = T.status_class == SUCCESS
_tokens = T.input_tokens + T.output_tokens + T.cache_read_tokens
_speed = case(
    (
        and_(T.streamed, T.ttft_ms.is_not(None), T.latency_ms > T.ttft_ms),
        T.output_tokens * 1000.0 / (T.latency_ms - T.ttft_ms),
    ),
    (and_(~T.streamed, T.latency_ms > 0), T.output_tokens * 1000.0 / T.latency_ms),
    else_=None,
)


def _points(w: Window, values: dict[int, Any], fill: float | None, any_rows: bool) -> list[dict[str, Any]]:
    if not any_rows:
        return []
    return [{"t": iso(w.bucket_start(i)), "v": _f(values.get(i, fill)), "partial": w.partial(i)} for i in range(w.n)]


async def _series(
    s: AsyncSession, w: Window, scope: Scope, value: Any, fill: float | None, *extra: ColumnElement[bool]
) -> list[dict[str, Any]]:
    idx = _idx(w)
    rows = (await s.execute(select(idx, value).where(*_in(w, scope), *extra).group_by(idx))).all()
    return _points(w, {int(i): v for i, v in rows}, fill, bool(rows))


async def _split_series(
    s: AsyncSession, w: Window, scope: Scope, key: Any, value: Any, *extra: ColumnElement[bool]
) -> list[dict[str, Any]]:
    idx = _idx(w)
    q = select(key, idx, value).where(*_in(w, scope), *extra).group_by(key, idx)
    by: dict[str, dict[int, Any]] = defaultdict(dict)
    for name, i, v in (await s.execute(q)).all():
        by[name][int(i)] = v
    return [{"name": name, "points": _points(w, vals, 0, True)} for name, vals in sorted(by.items())]


def meta(scope: Scope, w: Window) -> dict[str, Any]:
    return {
        "scope": scope.kind,
        "range": w.range,
        "bucket_s": w.bucket_s,
        "start": iso(w.start),
        "end": iso(w.end),
        "no_group": scope.empty,
    }


async def _names(s: AsyncSession, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = await s.execute(select(User.id, User.display_name, User.username).where(User.id.in_(ids)))
    return {i: d or u or i for i, d, u in rows.all()}


# ------------------------------------------------------------------------------------------------- tabs
async def overview(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    tot = (
        await s.execute(
            select(
                func.count(),
                func.count().filter(_ok),
                func.coalesce(func.sum(_tokens), 0),
                func.coalesce(func.sum(T.input_tokens), 0),
                func.coalesce(func.sum(T.cache_read_tokens), 0),
                func.coalesce(func.sum(T.cost_list_usd), 0),
                _pct(0.5, T.ttft_ms).filter(_ok),
                _pct(0.95, T.ttft_ms).filter(_ok),
            ).where(*_in(w, scope))
        )
    ).one()
    n, ok, tokens, inp, cache, cost, t50, t95 = tot
    prev_q = select(func.coalesce(func.sum(T.cost_list_usd), 0)).where(
        *scope.rows(), T.ts >= _dt(w.start - w.length_s), T.ts < _dt(w.start)
    )
    prev = await s.scalar(prev_q)
    change = None if not prev else (float(cost) - float(prev)) / float(prev) * 100
    top_models = (
        await s.execute(
            select(T.model, func.count().label("n"))
            .where(*_in(w, scope))
            .group_by(T.model)
            .order_by(func.count().desc(), T.model)
            .limit(TOP_N)
        )
    ).all()
    top_people = None
    if scope.kind != "me":
        rows = (
            await s.execute(
                select(T.user_id, func.sum(T.cost_list_usd).label("c"))
                .where(*_in(w, scope))
                .group_by(T.user_id)
                .order_by(func.sum(T.cost_list_usd).desc(), T.user_id)
                .limit(TOP_N)
            )
        ).all()
        names = await _names(s, [u for u, _ in rows])
        top_people = [{"name": names.get(u, u), "value": float(c)} for u, c in rows]
    return {
        "meta": meta(scope, w),
        "requests": n,
        "success_rate": _ratio(ok, n),
        "total_tokens": int(tokens),
        "cache_share": _ratio(cache, int(inp) + int(cache)),
        "cost_usd": float(cost),
        "cost_change_pct": change,
        "ttft_p50_ms": _f(t50),
        "ttft_p95_ms": _f(t95),
        "requests_over_time": await _series(s, w, scope, func.count(), 0),
        "cost_over_time": await _series(s, w, scope, func.sum(T.cost_list_usd), 0),
        "top_models": [{"name": m, "value": float(c)} for m, c in top_models],
        "top_people": top_people,
    }


async def cost(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    n, hits, inp, out, cache, usd = (
        await s.execute(
            select(
                func.count(),
                func.count().filter(T.cache_read_tokens > 0),
                func.coalesce(func.sum(T.input_tokens), 0),
                func.coalesce(func.sum(T.output_tokens), 0),
                func.coalesce(func.sum(T.cache_read_tokens), 0),
                func.coalesce(func.sum(T.cost_list_usd), 0),
            ).where(*_in(w, scope))
        )
    ).one()
    family = func.coalesce(T.provider_family, func.split_part(T.model, "/", 1))
    providers = (
        await s.execute(
            select(family, func.sum(T.cost_list_usd))
            .where(*_in(w, scope))
            .group_by(family)
            .order_by(func.sum(T.cost_list_usd).desc())
        )
    ).all()
    models = (
        await s.execute(
            select(
                T.model,
                func.count(),
                func.sum(T.input_tokens),
                func.sum(T.output_tokens),
                func.sum(T.cache_read_tokens),
                func.sum(T.cost_list_usd),
                func.bool_or(T.cost_estimate),
            )
            .where(*_in(w, scope))
            .group_by(T.model)
            .order_by(func.sum(T.cost_list_usd).desc(), T.model)
        )
    ).all()
    return {
        "meta": meta(scope, w),
        "cost_usd": float(usd),
        "input_tokens": int(inp),
        "output_tokens": int(out),
        "cache_read_tokens": int(cache),
        "cache_hit_rate": _ratio(hits, n),
        "tokens_by_model": await _split_series(s, w, scope, T.model, func.sum(_tokens)),
        "cost_by_provider": [{"name": f, "value": float(c)} for f, c in providers],
        "models": [
            {
                "model": m,
                "requests": k,
                "input_tokens": int(i),
                "output_tokens": int(o),
                "cache_read_tokens": int(c),
                "cost_usd": float(u),
                "estimate": bool(e),
            }
            for m, k, i, o, c, u, e in models
        ],
    }


async def performance(
    s: AsyncSession, scope: Scope, w: Window, rooms: dict[str, list[dict[str, Any]]] | None = None
) -> dict[str, Any]:
    l50, l95, t50, t95, sp = (
        await s.execute(
            select(
                _pct(0.5, T.latency_ms),
                _pct(0.95, T.latency_ms),
                _pct(0.5, T.ttft_ms),
                _pct(0.95, T.ttft_ms),
                _pct(0.5, _speed),
            ).where(*_in(w, scope), _ok)
        )
    ).one()
    models = (
        await s.execute(
            select(T.model, _pct(0.5, T.ttft_ms), _pct(0.95, T.ttft_ms), _pct(0.5, T.latency_ms), _pct(0.5, _speed))
            .where(*_in(w, scope), _ok)
            .group_by(T.model)
            .order_by(func.count().desc(), T.model)
        )
    ).all()
    return {
        "meta": meta(scope, w),
        "latency_p50_ms": _f(l50),
        "latency_p95_ms": _f(l95),
        "ttft_p50_ms": _f(t50),
        "ttft_p95_ms": _f(t95),
        "output_speed_p50_tps": _f(sp),
        "latency_over_time": await _series(s, w, scope, _pct(0.5, T.latency_ms), None, _ok),
        "ttft_over_time": await _series(s, w, scope, _pct(0.5, T.ttft_ms), None, _ok),
        "models": [
            {
                "model": m,
                "ttft_p50_ms": _f(a),
                "ttft_p95_ms": _f(b),
                "latency_p50_ms": _f(c),
                "output_speed_p50_tps": _f(d),
                "room": (rooms or {}).get(m, []),
            }
            for m, a, b, c, d in models
        ],
    }


async def cooldowns(s: AsyncSession, r: aioredis.Redis | None, scope: Scope, now: float) -> int:
    """Accounts in scope whose ledger cooldown (`kc:cool:*` until_ms) is still running, any cause."""
    ids = (await s.scalars(select(Account.id).where(*scope.accounts(), ~Account.admin_removed))).all()
    if not ids or r is None:
        return 0
    pipe = r.pipeline(transaction=False)
    for a in ids:
        pipe.hget(keys.cooldown(account_id=str(a)), "until_ms")
    return sum(1 for u in await pipe.execute() if u and int(float(u)) > now * 1000)


async def reliability(
    s: AsyncSession, scope: Scope, w: Window, r: aioredis.Redis | None = None, now: float | None = None
) -> dict[str, Any]:
    n, ok, fo, sticky, pinned = (
        await s.execute(
            select(
                func.count(),
                func.count().filter(_ok),
                func.count().filter(_ok, T.failover),
                func.count().filter(T.sticky),
                func.count().filter(func.coalesce(T.pinned, False) | T.sticky),
            ).where(*_in(w, scope))
        )
    ).one()
    return {
        "meta": meta(scope, w),
        "success_rate": _ratio(ok, n),
        "errors": n - ok,
        "failover_count": fo if RETRY_ENABLED else None,
        "sticky_rate": _ratio(sticky, pinned),
        "accounts_in_cooldown": await cooldowns(s, r, scope, w.end if now is None else now),
        "errors_over_time": await _split_series(s, w, scope, T.status_class, func.count(), ~_ok),
    }


async def people(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    others = T.source.in_(("gift", "spare"))
    rows = (
        await s.execute(
            select(
                T.user_id,
                func.count(),
                func.coalesce(func.sum(_tokens), 0),
                func.coalesce(func.sum(T.cost_list_usd), 0),
                func.coalesce(func.sum(T.cost_list_usd).filter(others), 0),
            )
            .where(*_in(w, scope))
            .group_by(T.user_id)
            .order_by(func.sum(T.cost_list_usd).desc(), T.user_id)
        )
    ).all()
    users = [u for u, *_ in rows]
    names = await _names(s, users)
    owned: dict[str, int] = {}
    if users:
        q = (
            select(Account.owner_id, func.count())
            .where(Account.owner_id.in_(users), ~Account.admin_removed, Account.status != "removed")
            .group_by(Account.owner_id)
        )
        owned = {u: k for u, k in (await s.execute(q)).all()}
    return {
        "meta": meta(scope, w),
        "people": [
            {
                "person": {"user_id": u, "name": names.get(u, u)},
                "requests": k,
                "tokens": int(tok),
                "cost_usd": float(c),
                "own_accounts": owned.get(u, 0),
                "used_from_others_pct": None if not c else float(o) / float(c) * 100,
            }
            for u, k, tok, c, o in rows
        ],
    }


async def accounts(s: AsyncSession, r: aioredis.Redis, scope: Scope, w: Window, now: float) -> dict[str, Any]:
    """Accounts in scope (me: own; group: the group's; all: every one) with ledger windows, split and spend; the
    value this month at list price from `request_events`."""
    from . import ledger

    q = (
        select(Account, User.display_name)
        .join(User, User.id == Account.owner_id)
        .where(*scope.accounts(), ~Account.admin_removed, Account.status != "removed")
        .order_by(Account.label, Account.id)
    )
    rows = (await s.execute(q)).all()
    ids = [a.id for a, _ in rows]
    value: dict[Any, Any] = {}
    if ids:
        vq = (
            select(T.account_id, func.sum(T.cost_list_usd))
            .where(T.account_id.in_(ids), T.ts >= ledger.month_start(now), T.ts < _dt(now))
            .group_by(T.account_id)
        )
        value = dict((await s.execute(vq)).all())
    live = await ledger.accounts(r, [str(i) for i in ids], int(now * 1000)) if ids else {}
    out = []
    for a, name in rows:
        led = live.get(str(a.id), {"windows": [], "spend_7d": 0.0})
        dollar = a.plan in ("metered", "prepaid")
        out.append(
            {
                "id": a.id,
                "label": a.label,
                "owner": {"user_id": a.owner_id, "name": name or a.owner_id},
                "plan": a.plan,
                "status": a.status,
                "windows": [] if dollar else led["windows"],
                "spend_7d_usd": led["spend_7d"] if dollar else None,
                "weekly_budget_usd": a.weekly_budget_usd,
                "value_this_month_usd": float(value.get(a.id) or 0),
                "fee_usd": None if a.subscription_fee_usd is None else float(a.subscription_fee_usd),
            }
        )
    return {"meta": meta(scope, w), "accounts": out}


async def rooms(
    s: AsyncSession, r: aioredis.Redis, user_id: str, group_id: str, now: float
) -> dict[str, list[dict[str, Any]]]:
    from . import ledger

    rows = (
        await s.execute(
            select(Account.id, Account.label, Account.deployment_id).where(
                Account.group_id == group_id, Account.deployment_id.is_not(None)
            )
        )
    ).all()
    labels = {str(i): label for i, label, _ in rows}
    return await ledger.rooms(r, user_id, group_id, {d for *_, d in rows if d}, labels, int(now * 1000))


async def usable_models(s: AsyncSession, group_id: str) -> set[str]:
    """Models served by the group's live accounts (their allow-lists)."""
    q = select(Account.models).where(
        Account.group_id == group_id, ~Account.admin_removed, ~Account.admin_disabled, Account.status != "removed"
    )
    return {m for models in (await s.scalars(q)).all() for m in models or []}
