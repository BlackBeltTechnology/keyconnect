"""KPI computations over `request_events` (+ ledger and accounts where the tab needs them). WP-kpi.

Every function returns a dict shaped like its `routes/kpi.py` response model. Formulas (scenario-gap answers
G44-G48): cache share = cache_read / (input + cache_read) tokens; cache hit rate = share of requests with
cache_read > 0; a zero denominator gives null; output speed = output / (latency - TTFT) when streamed, output /
latency otherwise; "used from others" = share of list-price cost served by other people's accounts (sources
gift and spare). Latency, TTFT and speed use successful requests only. Series are empty lists when the range
holds no request (usage-kpis "Empty results").

Sources (P311): every tab aggregates one row source with the columns of `request_rollup` (`requests` and the
`*_n` counts are summed). Small reads use the raw rows (`requests` = 1 per row) and exact `percentile_cont`
(linear interpolation). A 7d/30d read for scope group or all over more than `ROLLUP_MIN_ROWS` requests reads
the rollups for the whole buckets inside the range (daily, then hourly at the edges) plus the raw rows of the
sub-hour edges, materialised once per request in temp tables; its percentiles are nearest-rank over the
log-binned histograms (bin mean as value: exact for a single value, within the 20% bin width otherwise).
The histogram rollups hold no person: with a people filter the histogram is built once from the raw rows of
the window.
"""

import itertools
import math
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.ledger import keys
from sqlalchemy import (
    ColumnElement,
    Float,
    FromClause,
    Integer,
    and_,
    case,
    cast,
    column,
    false,
    func,
    literal,
    literal_column,
    or_,
    select,
    table,
    text,
    true,
    union_all,
    values,
)
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Account, Device, RequestEventRow, RequestRollup, RequestRollupHist, User, WebSession
from ..identity import store as identity_store
from .buckets import Window, iso

T = RequestEventRow.__table__.c
R = RequestRollup.__table__.c
H = RequestRollupHist.__table__.c
RETRY_ENABLED = True  # retry spike 2.2 passed (`num_retries: 1`); False hides the failover count (None)
TOP_N = 10
COMPARED = 5  # models drawn against each other over time, most expensive first (the order of the filters)
SUCCESS = "success"
ROLLUP_MIN_ROWS = 50_000
ROLLUP_MIN_ROWS_PEOPLE = 10_000  # one person's rows lie all over the table: histograms earlier
ROLLUP_BUCKETS = {"7d": 3600, "30d": 86400}  # range -> rollup bucket (= the range's KPI bucket)
KEYS = ("t", "group_id", "user_id", "model", "provider_family", "source", "status_class")
SUMS = (
    "requests",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cost_list_usd",
    "cache_hit_n",
    "cost_estimate_n",
    "failover_n",
    "sticky_n",
    "pinned_n",
)
METRICS = {"ttft_ms": 1, "latency_ms": 2, "speed": 3}  # request_rollup_hist.metric
_seq = itertools.count()


@dataclass(frozen=True)
class Scope:
    kind: str  # me|group|all
    user_id: str
    group_id: str | None = None  # group scope: the group; all scope: optional filter
    empty: bool = False  # admin without a group on me/group: no data, "You have no group"
    models: tuple[str, ...] = ()  # only these models (none: all)
    people: tuple[str, ...] = ()  # only these user ids (none: all; scope me: always the caller)

    def rows(self) -> list[ColumnElement[bool]]:
        return self.on(T)

    def on(self, c: Any) -> list[ColumnElement[bool]]:
        """The scope's filter on any table with `user_id`, `group_id` and `model` columns."""
        if self.empty:
            return [false()]
        out = [c.model.in_(self.models)] if self.models else []
        if self.kind == "me":
            return [*out, c.user_id == self.user_id]
        if self.people:
            out.append(c.user_id.in_(self.people))
        return [*out, c.group_id == self.group_id] if self.group_id else out

    def accounts(self) -> list[ColumnElement[bool]]:
        """Accounts of these owners that can answer one of these models."""
        if self.empty:
            return [false()]
        out: list[ColumnElement[bool]] = []
        if self.models:
            out.append(or_(*[Account.models.contains([m]) for m in self.models]))
        if self.kind == "me":
            return [*out, Account.owner_id == self.user_id]
        if self.people:
            out.append(Account.owner_id.in_(self.people))
        return [*out, Account.group_id == self.group_id] if self.group_id else out


@dataclass(frozen=True)
class Src:
    rows: FromClause  # KEYS + SUMS (+ ttft_ms, latency_ms, speed for raw rows)
    hist: FromClause | None  # rolled: t, model, metric, bin, n, total


def _dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def _ratio(num: float | int | None, den: float | int | None) -> float | None:
    return None if not den else float(num or 0) / float(den)


def _f(v: Any) -> float | None:
    return None if v is None else float(v)


_speed = case(
    (
        and_(T.streamed, T.ttft_ms.is_not(None), T.latency_ms > T.ttft_ms),
        T.output_tokens * 1000.0 / (T.latency_ms - T.ttft_ms),
    ),
    (and_(~T.streamed, T.latency_ms > 0), T.output_tokens * 1000.0 / T.latency_ms),
    else_=None,
)


def _raw(*where: ColumnElement[bool]) -> Any:
    """Raw rows in the shape of the rollup (one request each)."""
    return select(
        T.ts.label("t"),
        T.group_id,
        T.user_id,
        T.model,
        func.coalesce(T.provider_family, "").label("provider_family"),
        T.source,
        T.status_class,
        literal(1).label("requests"),
        T.input_tokens,
        T.output_tokens,
        T.cache_read_tokens,
        T.cost_list_usd,
        case((T.cache_read_tokens > 0, 1), else_=0).label("cache_hit_n"),
        T.cost_estimate.cast(Integer).label("cost_estimate_n"),
        T.failover.cast(Integer).label("failover_n"),
        T.sticky.cast(Integer).label("sticky_n"),
        (func.coalesce(T.pinned, False) | T.sticky).cast(Integer).label("pinned_n"),
        T.ttft_ms,
        T.latency_ms,
        _speed.label("speed"),
    ).where(*where)


def _cover(
    lo: float, hi: float, levels: tuple[int, ...]
) -> tuple[list[tuple[int, int, int]], list[tuple[float, float]]]:
    """Split [lo, hi) into whole rollup buckets, coarsest level first, and the raw rest: ([(bucket_s, from, to)],
    [(from, to)])."""
    if lo >= hi:
        return [], []
    if not levels:
        return [], [(lo, hi)]
    b = levels[0]
    a, z = math.ceil(lo / b) * b, math.floor(hi / b) * b
    if a >= z:
        return _cover(lo, hi, levels[1:])
    segs, raw = [(b, a, z)], []
    for x, y in ((lo, a), (z, hi)):
        s2, r2 = _cover(x, y, levels[1:])
        segs += s2
        raw += r2
    return segs, raw


def _rebin(b: int, t: Any) -> Any:
    return func.date_bin(literal_column(f"interval '{b} seconds'"), t, literal_column("timestamptz 'epoch'"))


async def _temp(s: AsyncSession, prefix: str, cols: dict[str, str], rows: Any) -> FromClause:
    name = f"{prefix}_{next(_seq)}"
    await s.execute(text(f"CREATE TEMP TABLE {name} ({', '.join(f'{k} {v}' for k, v in cols.items())}) ON COMMIT DROP"))
    tmp = table(name, *[column(k) for k in cols])
    await s.execute(tmp.insert().from_select(list(cols), rows))
    return tmp


async def _rolled_up(s: AsyncSession, scope: Scope, start: float, end: float, b: int, hist: bool) -> Src:
    """Temp tables of the scope's rows in [start, end), re-bucketed to `b`: whole buckets from the rollups (the
    window's level, then hourly), the sub-hour rest from raw rows."""
    segs, raw = _cover(start, end, tuple(lvl for lvl in sorted(set(ROLLUP_BUCKETS.values()), reverse=True) if lvl <= b))
    e = _raw(*scope.rows(), or_(false(), *[and_(T.ts >= _dt(x), T.ts < _dt(y)) for x, y in raw])).subquery("e")
    parts: list[Any] = [
        select(_rebin(b, R.t).label("t"), *[R[k] for k in KEYS[1:] + SUMS]).where(
            R.bucket_s == lvl, R.t >= _dt(x), R.t < _dt(y), *scope.on(R)
        )
        for lvl, x, y in segs
    ]
    parts.append(select(_rebin(b, e.c.t).label("t"), *[e.c[k] for k in KEYS[1:] + SUMS]))
    u = union_all(*parts).subquery("u")
    keys_u = [u.c[k] for k in KEYS]
    rows = select(*keys_u, *[func.sum(u.c[k]) for k in SUMS]).group_by(*keys_u)
    tmp = await _temp(
        s, "kpi_src", {"t": "timestamptz", **{k: "text" for k in KEYS[1:]}, **{k: "numeric" for k in SUMS}}, rows
    )
    if not hist:
        return Src(tmp, None)
    if scope.people:  # the histogram rollups hold no person: one from the raw rows of the whole window
        segs = []
        e = _raw(*scope.rows(), T.ts >= _dt(start), T.ts < _dt(end)).subquery("e")
    hparts: list[Any] = [
        select(_rebin(b, H.t).label("t"), H.model, H.metric, H.bin, H.n, H.total).where(
            H.bucket_s == lvl, H.t >= _dt(x), H.t < _dt(y), *scope.on(H)
        )
        for lvl, x, y in segs
    ]
    # one pass over the raw rows, however many metrics: VALUES (code, value) beside each row
    m = (
        values(column("metric", Integer), column("v", Float), name="m")
        .data([(literal_column(str(code)), cast(e.c[metric], Float)) for metric, code in METRICS.items()])
        .lateral()
    )
    hparts.append(
        select(
            _rebin(b, e.c.t).label("t"),
            e.c.model,
            m.c.metric,
            func.kc_rollup_bin(m.c.v).label("bin"),
            literal(1).label("n"),
            m.c.v.label("total"),
        )
        .select_from(e.join(m, true()))
        .where(e.c.status_class == SUCCESS, m.c.v.is_not(None))
    )
    h = union_all(*hparts).subquery("h")
    hkeys = [h.c.t, h.c.model, h.c.metric, h.c.bin]
    hrows = select(*hkeys, func.sum(h.c.n), func.sum(h.c.total)).group_by(*hkeys)
    cols = {"t": "timestamptz", "model": "text", "metric": "int", "bin": "int", "n": "bigint", "total": "float8"}
    return Src(tmp, await _temp(s, "kpi_hist", cols, hrows))


def _hourly(scope: Scope, start: float, end: float) -> FromClause:
    """(t, requests) of the scope from the hourly rollups, raw rows at the edges: counted where they are, without the
    copy `_rolled_up` makes (every person and model of 720 hours)."""
    segs, raw = _cover(start, end, (3600,))
    parts: list[Any] = [
        select(R.t.label("t"), R.requests.label("requests")).where(
            R.bucket_s == lvl, R.t >= _dt(x), R.t < _dt(y), *scope.on(R)
        )
        for lvl, x, y in segs
    ]
    e = _raw(*scope.rows(), or_(false(), *[and_(T.ts >= _dt(x), T.ts < _dt(y)) for x, y in raw])).subquery("e")
    parts.append(select(e.c.t.label("t"), e.c.requests.label("requests")))
    return union_all(*parts).subquery("hourly")


async def _rollup_bucket(s: AsyncSession, scope: Scope, w: Window) -> int | None:
    """The rollup bucket to read this window from, or None for the raw rows."""
    b = ROLLUP_BUCKETS.get(w.range)
    if b is None or scope.kind == "me" or scope.empty:
        return None
    if ROLLUP_MIN_ROWS > 0:
        q = select(func.coalesce(func.sum(R.requests), 0)).where(
            R.bucket_s == b, R.t >= _dt(w.first), R.t < _dt(w.end), *scope.on(R)
        )
        if int(await s.scalar(q) or 0) <= (
            min(ROLLUP_MIN_ROWS, ROLLUP_MIN_ROWS_PEOPLE) if scope.people else ROLLUP_MIN_ROWS
        ):
            return None
    return b


async def source(
    s: AsyncSession, scope: Scope, w: Window, start: float | None = None, end: float | None = None, hist: bool = True
) -> Src:
    """Rows of the scope in [start, end) (default: the window)."""
    start = w.start if start is None else start
    end = w.end if end is None else end
    b = await _rollup_bucket(s, scope, w)
    if b is None:
        raw = _raw(*scope.rows(), T.ts >= _dt(start), T.ts < _dt(end))
        if w.range not in ROLLUP_BUCKETS or scope.empty:
            return Src(raw.subquery("src"), None)
        # days of rows: read once, a page asks them for a dozen numbers (one busy person's lie all over the table)
        cols = {"t": "timestamptz", **{k: "text" for k in KEYS[1:]}, **{k: "numeric" for k in SUMS}}
        return Src(await _temp(s, "kpi_raw", cols | {k: "float8" for k in METRICS}, raw), None)
    return await _rolled_up(s, scope, start, end, b, hist)


def _sum(col: Any, *where: ColumnElement[bool]) -> Any:
    agg = func.sum(col)
    return func.coalesce(agg.filter(*where) if where else agg, 0)


def _idx(c: Any, w: Window) -> Any:
    return func.floor((func.extract("epoch", c.t) - w.first) / w.bucket_s).cast(Integer).label("idx")


def _key(src: FromClause, by: str | None, w: Window) -> Any:
    if by is None:
        return literal(0).label("k")
    return _idx(src.c, w) if by == "idx" else src.c[by]


def _nearest_rank(bins: list[tuple[int, float]], q: float) -> float | None:
    """`bins`: (count, total) in bin order; the mean of the bin holding rank ceil(q * N)."""
    n = sum(k for k, _ in bins)
    if n <= 0:
        return None
    rank, cum = max(1, math.ceil(q * n)), 0
    for k, total in bins:
        cum += k
        if k > 0 and cum >= rank:
            return total / k
    return None


async def _pcts(
    s: AsyncSession, src: Src, metric: str, qs: tuple[float, ...], w: Window, by: str | None = None
) -> dict[Any, list[float | None]]:
    """Percentiles of a metric over successful requests, per key (by None: key 0)."""
    if src.hist is None:
        c = src.rows.c
        k = _key(src.rows, by, w)
        q = select(k, *[func.percentile_cont(x).within_group(c[metric].asc()) for x in qs]).where(
            c.status_class == SUCCESS
        )
        if by is not None:
            q = q.group_by(k)
        rows = (await s.execute(q)).all()
        return {r[0]: [_f(v) for v in r[1:]] for r in rows if by is None or any(v is not None for v in r[1:])}
    hc = src.hist.c
    k = _key(src.hist, by, w)
    q = (
        select(k, hc.bin, func.sum(hc.n), func.sum(hc.total))
        .where(hc.metric == METRICS[metric])
        .group_by(k, hc.bin)
        .order_by(k, hc.bin)
    )
    by_key: dict[Any, list[tuple[int, float]]] = defaultdict(list)
    for key, _, n, total in (await s.execute(q)).all():
        by_key[key].append((int(n), float(total)))
    out = {key: [_nearest_rank(bins, x) for x in qs] for key, bins in by_key.items()}
    return out if by is not None else {0: out.get(0, [None] * len(qs))}


def _points(w: Window, values: dict[int, Any], fill: float | None, any_rows: bool) -> list[dict[str, Any]]:
    if not any_rows:
        return []
    return [{"t": iso(w.bucket_start(i)), "v": _f(values.get(i, fill)), "partial": w.partial(i)} for i in range(w.n)]


async def _series(
    s: AsyncSession, w: Window, src: Src, value: Any, *where: ColumnElement[bool], fill: float | None = 0
) -> list[dict]:
    idx = _idx(src.rows.c, w)
    q = select(idx, value).select_from(src.rows).where(*where).group_by(idx)
    rows = (await s.execute(q)).all()
    return _points(w, {int(i): v for i, v in rows}, fill, bool(rows))


async def _pct_series(s: AsyncSession, w: Window, src: Src, metric: str) -> list[dict[str, Any]]:
    """p50 as `v` and p95 per bucket; buckets without successful requests are null (not 0)."""
    vals = {int(i): v for i, v in (await _pcts(s, src, metric, (0.5, 0.95), w, "idx")).items()}
    pts = _points(w, {i: v[0] for i, v in vals.items()}, None, bool(vals))
    for i, p in enumerate(pts):
        p["p95"] = _f(vals.get(i, (None, None))[1])
    return pts


async def _model_series(
    s: AsyncSession, w: Window, src: Src, metric: str, models: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """p50 per bucket for each of `models` (null where it had no successful request), drawn against each other."""
    by: dict[str, dict[int, float | None]] = defaultdict(dict)
    rows: Any
    if not models:
        return {}
    if src.hist is None:
        c = src.rows.c
        idx = _idx(c, w)
        q = (
            select(c.model, idx, func.percentile_cont(0.5).within_group(c[metric].asc()))
            .where(c.status_class == SUCCESS, c.model.in_(models))
            .group_by(c.model, idx)
        )
        for m, i, v in (await s.execute(q)).all():
            by[m][int(i)] = v
    else:
        hc = src.hist.c
        idx = _idx(hc, w)
        q = (
            select(hc.model, idx, hc.bin, func.sum(hc.n), func.sum(hc.total))
            .where(hc.metric == METRICS[metric], hc.model.in_(models))
            .group_by(hc.model, idx, hc.bin)
            .order_by(hc.model, idx, hc.bin)
        )
        bins: dict[tuple[str, int], list[tuple[int, float]]] = defaultdict(list)
        rows = (await s.execute(q)).all()
        for m, i, _, n, ms in rows:
            bins[m, int(i)].append((int(n), float(ms)))
        for (m, i), b in bins.items():
            by[m][i] = _nearest_rank(b, 0.5)
    return {m: _points(w, by[m], None, True) for m in models}


async def _split_series(
    s: AsyncSession, w: Window, src: Src, key: str, value: Any, *where: ColumnElement[bool]
) -> list[dict[str, Any]]:
    c = src.rows.c
    idx = _idx(c, w)
    q = select(c[key], idx, value).where(*where).group_by(c[key], idx)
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


def _tokens(c: Any) -> Any:
    return c.input_tokens + c.output_tokens + c.cache_read_tokens


# ------------------------------------------------------------------------------------------------- tabs
async def overview(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    src = await source(s, scope, w)
    c = src.rows.c
    ok = c.status_class == SUCCESS
    n, good, tokens, inp, cache, cost = (
        await s.execute(
            select(
                _sum(c.requests),
                _sum(c.requests, ok),
                _sum(_tokens(c)),
                _sum(c.input_tokens),
                _sum(c.cache_read_tokens),
                _sum(c.cost_list_usd),
            )
        )
    ).one()
    t50, t95 = (await _pcts(s, src, "ttft_ms", (0.5, 0.95), w))[0]
    prev_src = await source(s, scope, w, w.start - w.length_s, w.start, hist=False)
    prev = await s.scalar(select(_sum(prev_src.rows.c.cost_list_usd)))
    change = None if not prev else (float(cost) - float(prev)) / float(prev) * 100
    top_models = (
        await s.execute(
            select(c.model, func.sum(c.requests))
            .group_by(c.model)
            .order_by(func.sum(c.requests).desc(), c.model)
            .limit(TOP_N)
        )
    ).all()
    top_people = None
    if scope.kind != "me":
        rows = (
            await s.execute(
                select(c.user_id, func.sum(c.cost_list_usd))
                .group_by(c.user_id)
                .order_by(func.sum(c.cost_list_usd).desc(), c.user_id)
                .limit(TOP_N)
            )
        ).all()
        names = await _names(s, [u for u, _ in rows])
        top_people = [{"name": names.get(u, u), "value": float(v)} for u, v in rows]
    return {
        "meta": meta(scope, w),
        "requests": int(n),
        "success_rate": _ratio(good, n),
        "total_tokens": int(tokens),
        "cache_share": _ratio(cache, int(inp) + int(cache)),
        "cost_usd": float(cost),
        "cost_change_pct": change,
        "ttft_p50_ms": t50,
        "ttft_p95_ms": t95,
        "requests_over_time": await _series(s, w, src, func.sum(c.requests)),
        "cost_over_time": await _series(s, w, src, func.sum(c.cost_list_usd)),
        "top_models": [{"name": m, "value": float(v)} for m, v in top_models],
        "top_people": top_people,
    }


async def cost(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    src = await source(s, scope, w, hist=False)
    c = src.rows.c
    n, hits, inp, out, cache, usd = (
        await s.execute(
            select(
                _sum(c.requests),
                _sum(c.cache_hit_n),
                _sum(c.input_tokens),
                _sum(c.output_tokens),
                _sum(c.cache_read_tokens),
                _sum(c.cost_list_usd),
            )
        )
    ).one()
    family = func.coalesce(func.nullif(c.provider_family, ""), func.split_part(c.model, "/", 1))
    providers = (
        await s.execute(
            select(family, func.sum(c.cost_list_usd)).group_by(family).order_by(func.sum(c.cost_list_usd).desc())
        )
    ).all()
    models = (
        await s.execute(
            select(
                c.model,
                func.sum(c.requests),
                func.sum(c.input_tokens),
                func.sum(c.output_tokens),
                func.sum(c.cache_read_tokens),
                func.sum(c.cost_list_usd),
                func.sum(c.cost_estimate_n),
            )
            .group_by(c.model)
            .order_by(func.sum(c.cost_list_usd).desc(), c.model)
        )
    ).all()
    return {
        "meta": meta(scope, w),
        "cost_usd": float(usd),
        "input_tokens": int(inp),
        "output_tokens": int(out),
        "cache_read_tokens": int(cache),
        "cache_hit_rate": _ratio(hits, n),
        "tokens_by_model": await _split_series(s, w, src, "model", func.sum(_tokens(c))),
        "cost_by_provider": [{"name": f, "value": float(v)} for f, v in providers],
        "models": [
            {
                "model": m,
                "requests": int(k),
                "input_tokens": int(i),
                "output_tokens": int(o),
                "cache_read_tokens": int(cr),
                "cost_usd": float(u),
                "estimate": bool(e),
            }
            for m, k, i, o, cr, u, e in models
        ],
    }


USAGE = ("requests", "input", "output", "cache_read", "cost")


def _usage_sums(c: Any) -> list[Any]:
    return [
        _sum(c.requests),
        _sum(c.input_tokens),
        _sum(c.output_tokens),
        _sum(c.cache_read_tokens),
        _sum(c.cost_list_usd),
    ]


def _usage_row(values: Any) -> dict[str, Any]:
    *counts, usd = values
    return {**dict(zip(USAGE, (int(v) for v in counts), strict=False)), "cost": float(usd)}


async def usage(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    """The Usage page: every number counts only the scope's models; `models` still lists every model of the range, most
    expensive first, so the page can offer the others. `hours` (7d and 30d) is per hour, so the browser can show
    weekdays in its own time zone."""
    every = replace(scope, models=())
    whole = (await source(s, every, w, hist=False)).rows

    def only(rows: FromClause) -> FromClause:
        return select(rows).where(rows.c.model.in_(scope.models)).subquery("only") if scope.models else rows

    c, o = only(whole).c, whole.c
    per_model = await s.execute(
        select(o.model, *_usage_sums(o), _sum(o.cost_estimate_n))
        .group_by(o.model)
        .order_by(func.sum(o.cost_list_usd).desc(), func.sum(o.requests).desc(), o.model)
    )
    idx = _idx(c, w)
    buckets: dict[str, dict[int, Any]] = defaultdict(dict)
    for model, i, *sums in (await s.execute(select(c.model, idx, *_usage_sums(c)).group_by(c.model, idx))).all():
        buckets[model][int(i)] = sums
    by_source = await s.execute(select(c.source, *_usage_sums(c)).group_by(c.source))
    sources = {k: _usage_row(v) for k, *v in by_source.all()}
    before = only((await source(s, every, w, w.start - w.length_s, w.start, hist=False)).rows).c
    hours = None
    if w.range in ROLLUP_BUCKETS:
        rolled = await _rollup_bucket(s, every, w)
        h = (only(whole) if rolled is None else _hourly(scope, w.start, w.end)).c
        t = _rebin(3600, h.t)
        found = (await s.execute(select(t, func.sum(h.requests)).group_by(t).order_by(t))).all()
        hours = [{"t": iso(at.timestamp()), "requests": int(n)} for at, n in found]
    return {
        "meta": meta(scope, w),
        "totals": _usage_row((await s.execute(select(*_usage_sums(c)))).one()),
        "previous": _usage_row((await s.execute(select(*_usage_sums(before)))).one()),
        "series": {
            m: [{"t": iso(w.bucket_start(i)), **_usage_row(found.get(i, (0,) * len(USAGE)))} for i in range(w.n)]
            for m, found in buckets.items()
        },
        # `shared`, `none` (refused) and any source added later too: the rows always add up to the totals
        "sources": {k: _usage_row((0,) * len(USAGE)) for k in ("own", "gift", "spare")} | sources,
        "hours": hours,
        "models": [{"model": m, **_usage_row(v), "estimate": bool(e)} for m, *v, e in per_model.all()],
    }


async def performance(
    s: AsyncSession, scope: Scope, w: Window, rooms: dict[str, list[dict[str, Any]]] | None = None
) -> dict[str, Any]:
    """`models` lists every model of the range, also with a model filter, so the page can offer the others; all the
    rest counts only the filtered ones."""
    src = await source(s, scope, w)
    every = await source(s, replace(scope, models=()), w) if scope.models else src
    c, o = src.rows.c, every.rows.c
    l50, l95 = (await _pcts(s, src, "latency_ms", (0.5, 0.95), w))[0]
    t50, t95 = (await _pcts(s, src, "ttft_ms", (0.5, 0.95), w))[0]
    (sp,) = (await _pcts(s, src, "speed", (0.5,), w))[0]
    order = list(
        await s.scalars(
            select(o.model)
            .where(o.status_class == SUCCESS)
            .group_by(o.model)
            .order_by(func.sum(o.requests).desc(), o.model)
        )
    )
    top = list(
        await s.scalars(
            select(c.model)
            .where(c.status_class == SUCCESS)
            .group_by(c.model)
            .order_by(func.sum(c.cost_list_usd).desc(), func.sum(c.requests).desc(), c.model)
            .limit(COMPARED)
        )
    )
    ttft = await _pcts(s, every, "ttft_ms", (0.5, 0.95), w, "model")
    lat = await _pcts(s, every, "latency_ms", (0.5,), w, "model")
    speed = await _pcts(s, every, "speed", (0.5,), w, "model")
    return {
        "meta": meta(scope, w),
        "latency_p50_ms": l50,
        "latency_p95_ms": l95,
        "ttft_p50_ms": t50,
        "ttft_p95_ms": t95,
        "output_speed_p50_tps": sp,
        "latency_over_time": await _pct_series(s, w, src, "latency_ms"),
        "ttft_over_time": await _pct_series(s, w, src, "ttft_ms"),
        "by_model": {
            "latency": await _model_series(s, w, src, "latency_ms", top),
            "ttft": await _model_series(s, w, src, "ttft_ms", top),
            "speed": await _model_series(s, w, src, "speed", top),
        },
        "models": [
            {
                "model": m,
                "ttft_p50_ms": ttft.get(m, [None, None])[0],
                "ttft_p95_ms": ttft.get(m, [None, None])[1],
                "latency_p50_ms": lat.get(m, [None])[0],
                "output_speed_p50_tps": speed.get(m, [None])[0],
                "room": (rooms or {}).get(m, []),
            }
            for m in order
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
    src = await source(s, scope, w, hist=False)
    c = src.rows.c
    ok = c.status_class == SUCCESS
    n, good, fo, sticky, pinned = (
        await s.execute(
            select(
                _sum(c.requests),
                _sum(c.requests, ok),
                _sum(c.failover_n, ok),
                _sum(c.sticky_n),
                _sum(c.pinned_n),
            )
        )
    ).one()
    return {
        "meta": meta(scope, w),
        "success_rate": _ratio(good, n),
        "errors": int(n) - int(good),
        "failover_count": int(fo) if RETRY_ENABLED else None,
        "sticky_rate": _ratio(sticky, pinned),
        "accounts_in_cooldown": await cooldowns(s, r, scope, w.end if now is None else now),
        "errors_over_time": await _split_series(s, w, src, "status_class", func.sum(c.requests), ~ok),
        "sticky_over_time": await _series(
            s, w, src, func.sum(c.sticky_n) * 1.0 / func.nullif(func.sum(c.pinned_n), 0), fill=None
        ),
    }


def _members(scope: Scope) -> list[ColumnElement[bool]]:
    """Current members of the scope's group(s): active users whose home group (membership records) is in scope."""
    if scope.empty:
        return [false()]
    home = identity_store.home_of()
    group = home == scope.group_id if scope.group_id else home.is_not(None)
    return [User.status == "active", group, *([User.id.in_(scope.people)] if scope.people else [])]


async def filters(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    """What the Models and People filters offer: every model used in the range, most expensive first, and every member
    of the scope plus whoever made a request in the range (a former member). People is empty for scope me."""
    scope = replace(scope, models=(), people=())
    c = (await source(s, scope, w, hist=False)).rows.c
    models = await s.scalars(
        select(c.model)
        .group_by(c.model)
        .order_by(func.sum(c.cost_list_usd).desc(), func.sum(c.requests).desc(), c.model)
    )
    out: dict[str, Any] = {"models": list(models), "people": []}
    if scope.kind == "me":
        return out
    ids = {
        *(await s.scalars(select(User.id).where(*_members(scope)))),
        *(await s.scalars(select(c.user_id).distinct())),
    }
    names = await _names(s, list(ids))
    people = [{"user_id": u, "name": names.get(u, u)} for u in ids]
    return {**out, "people": sorted(people, key=lambda p: (p["name"].casefold(), p["user_id"]))}


async def people(s: AsyncSession, scope: Scope, w: Window) -> dict[str, Any]:
    """Every current member of the scoped group(s), zero usage included (a removed member drops out; their requests
    stay with the group they were made in). Last sign-in = newest web/gate session or desktop device. Sorted by
    cost, then requests, descending, then name."""
    owned = (
        select(func.count())
        .where(Account.owner_id == User.id, ~Account.admin_removed, Account.status != "removed")
        .scalar_subquery()
    )
    last = func.greatest(
        select(func.max(WebSession.created_at)).where(WebSession.user_id == User.id).scalar_subquery(),
        select(func.max(Device.created_at)).where(Device.user_id == User.id).scalar_subquery(),
    )
    members = (
        await s.execute(select(User.id, User.display_name, User.username, owned, last).where(*_members(scope)))
    ).all()
    usage: dict[str, Any] = {}
    if members:
        src = await source(s, scope, w, hist=False)
        c = src.rows.c
        q = select(
            c.user_id,
            _sum(c.requests),
            _sum(_tokens(c)),
            _sum(c.cost_list_usd),
            _sum(c.cost_list_usd, c.source.in_(("gift", "spare"))),
        ).group_by(c.user_id)
        usage = {u: rest for u, *rest in (await s.execute(q)).all()}
    out: list[dict[str, Any]] = []
    for u, display, username, own, signed in members:
        k, tok, v, o = usage.get(u, (0, 0, 0, 0))
        out.append(
            {
                "person": {"user_id": u, "name": display or username or u},
                "requests": int(k),
                "tokens": int(tok),
                "cost_usd": float(v),
                "own_accounts": int(own),
                "used_from_others_pct": (0.0 if not k else None) if not v else float(o) / float(v) * 100,
                "signed_in": signed is not None,
                "last_sign_in": None if signed is None else iso(signed.timestamp()),
            }
        )
    out.sort(key=lambda p: (-p["cost_usd"], -p["requests"], p["person"]["name"].casefold(), p["person"]["user_id"]))
    return {"meta": meta(scope, w), "people": out}


async def accounts(s: AsyncSession, r: aioredis.Redis, scope: Scope, w: Window, now: float) -> dict[str, Any]:
    """Accounts in scope (me: own; group: the group's; all: every one) with ledger windows, split and spend; the
    value this month at list price from `request_events`."""
    from ..accounts.views import provider_names
    from . import ledger

    q = (
        select(Account, User.display_name)
        .outerjoin(User, User.id == Account.owner_id)  # group and shared accounts have no owner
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
    providers = await provider_names(s, {a.provider_id for a, _ in rows})
    out = []
    for a, name in rows:
        led = live.get(str(a.id), {"windows": [], "spend_7d": 0.0})
        dollar = a.plan in ("metered", "prepaid")
        out.append(
            {
                "id": a.id,
                "label": a.label,
                "provider_name": providers[a.provider_id],
                "owner": {"user_id": a.owner_id, "name": name or a.owner_id} if a.owner_id else None,
                "shared_all": a.shared_all,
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
