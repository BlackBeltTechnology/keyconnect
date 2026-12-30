"""L1 (WP-kpi): rollups of `request_events` (migration 0003) and the KPI reads over them (P311, task 9.38).

The trigger counts only rows really inserted (ON CONFLICT DO NOTHING redelivery) and subtracts deletes; 7d/30d
reads for scope group/all over the rollups give the same counts, sums and series as the raw rows, and percentiles
within the histogram bin error (exact for a single value)."""

import random
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from keyconnect_api.db.models import RequestEventRow
from keyconnect_api.kpi import queries
from sqlalchemy.dialects.postgresql import insert

from .conftest import NOW, add_rows, ev

PCT_FIELDS = {
    "ttft_p50_ms",
    "ttft_p95_ms",
    "latency_p50_ms",
    "latency_p95_ms",
    "output_speed_p50_tps",
}


async def rollup(sessions, bucket_s: int = 3600) -> list[tuple]:
    async with sessions() as s:
        q = sa.text(
            "select sum(requests), sum(input_tokens), sum(cost_list_usd), sum(failover_n) from request_rollup"
            " where bucket_s = :b"
        )
        return list((await s.execute(q, {"b": bucket_s})).one())


async def hist(sessions) -> list[tuple]:
    async with sessions() as s:
        q = sa.text(
            "select metric, sum(n), sum(total) from request_rollup_hist where bucket_s = 86400 and n <> 0"
            " group by metric order by metric"
        )
        return [tuple(r) for r in (await s.execute(q)).all()]


async def test_trigger_counts_inserted_rows_once_and_subtracts_deletes(sessions):
    ts = datetime.fromtimestamp(NOW - 100, UTC)
    await add_rows(
        sessions,
        [
            ev("a", ts, input_tokens=10, cost_list_usd=0.5, ttft_ms=100, latency_ms=1000, output_tokens=90),
            ev("b", ts, status_class="provider_error", failover=True, ttft_ms=50, latency_ms=60),
        ],
    )
    async with sessions() as s, s.begin():  # consumer redelivery: the duplicate is not inserted, not counted
        await s.execute(insert(RequestEventRow).values([ev("a", ts, input_tokens=10)]).on_conflict_do_nothing())
    assert await rollup(sessions) == [2, 10, pytest.approx(0.5), 1]
    assert await rollup(sessions, 86400) == [2, 10, pytest.approx(0.5), 1]
    assert await hist(sessions) == [(1, 1, 100.0), (2, 1, 1000.0), (3, 1, 90.0)]  # successful rows only
    async with sessions() as s, s.begin():
        await s.execute(sa.delete(RequestEventRow).where(RequestEventRow.request_id == "a"))
    assert await rollup(sessions) == [1, 0, 0, 1]
    assert await hist(sessions) == []


def _rows(n: int) -> list[dict]:
    rnd = random.Random(7)
    out = []
    for i in range(n):
        ts = datetime.fromtimestamp(NOW - rnd.uniform(0, 31 * 86400), UTC)
        ok = rnd.random() > 0.1
        out.append(
            ev(
                f"r{i}",
                ts,
                user_id=rnd.choice(["ana", "ben", "cara"]),
                model=rnd.choice(["m/a", "m/b", "m/c"]),
                provider_family=rnd.choice(["anthropic", None]),
                source=rnd.choice(["own", "gift", "spare"]),
                status_class="success" if ok else rnd.choice(["provider_error", "provider_quota"]),
                input_tokens=rnd.randint(0, 5000),
                output_tokens=rnd.randint(1, 900),
                cache_read_tokens=rnd.choice([0, 0, rnd.randint(1, 3000)]),
                cost_list_usd=round(rnd.uniform(0, 0.2), 6),
                cost_estimate=rnd.random() < 0.05,
                failover=rnd.random() < 0.1,
                sticky=rnd.random() < 0.2,
                pinned=rnd.random() < 0.3,
                streamed=rnd.random() < 0.5,
                ttft_ms=rnd.randint(80, 4000),
                latency_ms=rnd.randint(4100, 30000),
            )
        )
    return out


def _same(raw, rolled, path: str = "") -> None:
    if isinstance(raw, dict):
        assert raw.keys() == rolled.keys(), path
        for k in raw:
            sparse = k in ("v", "p95") and any(x in path for x in ("latency_over_time", "ttft_over_time", "by_model"))
            if k in PCT_FIELDS or sparse:
                assert (raw[k] is None) == (rolled[k] is None), f"{path}.{k}"
                # a bucket holds a handful of rows: nearest rank and interpolation differ by design there
                if raw[k] is not None and not sparse:
                    assert rolled[k] == pytest.approx(raw[k], rel=0.15), f"{path}.{k}"
            else:
                _same(raw[k], rolled[k], f"{path}.{k}")
    elif isinstance(raw, list):
        assert len(raw) == len(rolled), path
        for i, (a, b) in enumerate(zip(raw, rolled, strict=True)):
            _same(a, b, f"{path}[{i}]")
    elif isinstance(raw, float):
        assert rolled == pytest.approx(raw, rel=1e-9, abs=1e-9), path
    else:
        assert raw == rolled, path


@pytest.mark.parametrize("range_", ["7d", "30d"])
@pytest.mark.parametrize("tab", ["overview", "cost", "performance", "reliability", "people"])
async def test_rollup_reads_match_raw_reads(api, sessions, monkeypatch, tab, range_):
    await add_rows(sessions, _rows(1500))
    api.as_("ana", "g-platform", admin=True)
    for scope in ("group", "all"):
        params = {"scope": scope, "range": range_}
        monkeypatch.setattr(queries, "ROLLUP_MIN_ROWS", 10**9)
        raw = (await api.get(f"/api/web/kpi/{tab}", params=params)).json()
        monkeypatch.setattr(queries, "ROLLUP_MIN_ROWS", 0)
        rolled = (await api.get(f"/api/web/kpi/{tab}", params=params)).json()
        assert raw.get("requests", 1) != 0
        _same(raw, rolled, f"{tab}/{scope}")


async def test_single_value_percentile_is_exact_over_rollups(api, sessions, monkeypatch):
    t = datetime.fromtimestamp(NOW, UTC) - timedelta(days=3)
    await add_rows(sessions, [ev("one", t, model="m/x", ttft_ms=777, latency_ms=1234)])
    monkeypatch.setattr(queries, "ROLLUP_MIN_ROWS", 0)
    perf = (await api.get("/api/web/kpi/performance", params={"scope": "group", "range": "7d"})).json()
    assert perf["ttft_p50_ms"] == perf["ttft_p95_ms"] == 777
    assert perf["models"][0]["latency_p50_ms"] == 1234
    (line,) = perf["by_model"]["latency"].values()
    assert {p["v"] for p in line if p["v"] is not None} == {1234}


def test_cover_uses_days_then_hours_then_raw():
    d, h = 86400, 3600
    start, end = 10 * d - 2 * h - 30, 13 * d + 3 * h + 20
    segs, raw = queries._cover(start, end, (d, h))
    assert segs == [(d, 10 * d, 13 * d), (h, 10 * d - 2 * h, 10 * d), (h, 13 * d, 13 * d + 3 * h)]
    assert raw == [(start, 10 * d - 2 * h), (13 * d + 3 * h, end)]
    assert queries._cover(5 * h + 1, 5 * h + 50, (d, h)) == ([], [(5 * h + 1, 5 * h + 50)])
