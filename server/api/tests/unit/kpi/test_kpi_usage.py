"""Usage page (usage-kpis "Usage KPIs filtered by model"): filters, the period before, sources, hours and access."""

from datetime import UTC, datetime, timedelta

import pytest
from keyconnect_api.kpi import queries

from .conftest import NOW, add_rows, ev

URL = "/api/web/kpi/usage"
SONNET, GPT, KIMI = "anthropic/claude-sonnet-4-5", "openai/gpt-5.1", "kimi/k2"
T = datetime.fromtimestamp(NOW, UTC)


def _row(model: str, ago: timedelta, cost: float, source: str = "own", **kw):
    given = {"input_tokens": 100, "output_tokens": 10, "cache_read_tokens": 50, "cost_list_usd": cost, **kw}
    return ev(ts=T - ago, model=model, source=source, **given)


@pytest.fixture(params=["raw rows", "rollups"])
async def rows(request, sessions, monkeypatch):
    if request.param == "rollups":
        monkeypatch.setattr(queries, "ROLLUP_MIN_ROWS", 0)
    await add_rows(
        sessions,
        [
            _row(SONNET, timedelta(hours=1), 4),
            _row(SONNET, timedelta(days=2), 2, "gift"),
            _row(GPT, timedelta(hours=1), 1, "spare", user_id="ben"),
            _row(KIMI, timedelta(days=3), 0.5, cost_estimate=True),
            _row(SONNET, timedelta(days=9), 8),  # the period before
            _row(GPT, timedelta(days=9), 3),
            _row(SONNET, timedelta(hours=1), 99, user_id="olga", group_id="g-data"),
        ],
    )


async def _get(api, **params):
    r = await api.get(URL, params={"scope": "group", "range": "7d", **params})
    assert r.status_code == 200, r.text
    return r.json()


async def test_all_models(api, rows):
    d = await _get(api)
    assert d["totals"] == {"requests": 4, "input": 400, "output": 40, "cache_read": 200, "cost": 7.5}
    assert (d["previous"]["requests"], d["previous"]["cost"]) == (2, 11)
    assert {k: (v["cost"], v["requests"]) for k, v in d["sources"].items()} == {
        "own": (4.5, 2),
        "gift": (2, 1),
        "spare": (1, 1),
    }
    assert [(m["model"], m["requests"], m["cost"], m["estimate"]) for m in d["models"]] == [
        (SONNET, 2, 6, False),
        (GPT, 1, 1, False),
        (KIMI, 1, 0.5, True),
    ]
    assert {m: sum(p["cost"] for p in points) for m, points in d["series"].items()} == {SONNET: 6, GPT: 1, KIMI: 0.5}
    assert len({len(points) for points in d["series"].values()}) == 1
    assert sum(h["requests"] for h in d["hours"]) == 4
    assert all(h["t"].endswith(":00:00Z") for h in d["hours"])


async def test_two_models_chosen(api, rows):
    d = await _get(api, models=f"{SONNET},{KIMI}")
    assert (d["totals"]["requests"], d["totals"]["cost"]) == (3, 6.5)
    assert set(d["series"]) == {SONNET, KIMI}
    assert [m["model"] for m in d["models"]] == [SONNET, GPT, KIMI]  # still every model of the range, to tick
    assert {k: v["cost"] for k, v in d["sources"].items()} == {"own": 4.5, "gift": 2, "spare": 0}
    assert d["previous"]["cost"] == 8
    assert sum(h["requests"] for h in d["hours"]) == 3


async def test_every_request_is_in_exactly_one_source(api, rows, sessions):
    """Providers shared with all groups, refusals and a source this server does not know: the rows add up."""
    more = [_row(SONNET, timedelta(hours=1), c, source) for c, source in ((90, "shared"), (0, "none"), (3, "new"))]
    await add_rows(sessions, more)
    d = await _get(api)
    assert (d["sources"]["shared"]["cost"], d["sources"]["none"]["requests"], d["sources"]["new"]["cost"]) == (90, 1, 3)
    assert {k: sum(v[k] for v in d["sources"].values()) for k in d["totals"]} == d["totals"]


async def test_short_ranges_have_no_hours(api, rows):
    d = await _get(api, range="24h")
    assert d["hours"] is None and d["totals"]["requests"] == 2


async def test_empty_range(api):
    d = await _get(api)
    assert (d["series"], d["models"], d["hours"], d["totals"]["cost"]) == ({}, [], [], 0)


async def test_another_group_is_refused(api, rows):
    r = await api.get(URL, params={"scope": "group", "group_id": "g-data"})
    assert r.status_code == 403 and "totals" not in r.json()


@pytest.mark.parametrize("name", ["models", "people"])
async def test_too_many_chosen(api, name):
    r = await api.get(URL, params={name: ",".join(f"x{i}" for i in range(51))})
    assert r.status_code == 400


async def test_one_person_chosen(api, rows):
    d = await _get(api, people="ben")
    assert (d["totals"]["requests"], d["totals"]["cost"]) == (1, 1)
    assert [m["model"] for m in d["models"]] == [GPT]


async def test_people_never_reach_past_the_scope(api, rows):
    assert (await _get(api, people="olga"))["totals"]["requests"] == 0  # another group
    assert (await _get(api, scope="me", people="ben"))["totals"]["cost"] == 6.5  # me is always the caller


async def test_choices_of_the_filters(api, rows):
    r = await api.get("/api/web/kpi/filters", params={"scope": "group", "range": "7d"})
    d = r.json()
    assert d["models"] == [SONNET, GPT, KIMI]
    assert {"ana", "ben"} <= {p["user_id"] for p in d["people"]} and "olga" not in str(d)
    mine = (await api.get("/api/web/kpi/filters", params={"range": "7d"})).json()
    assert (mine["models"], mine["people"]) == ([SONNET, KIMI], [])


@pytest.mark.parametrize("tab", ["performance", "reliability", "people", "accounts", "overview", "cost"])
async def test_every_tab_takes_both_filters(api, rows, tab):
    params = {"scope": "group", "range": "7d", "models": GPT, "people": "ben"}
    r = await api.get(f"/api/web/kpi/{tab}", params=params)
    assert r.status_code == 200, r.text
    if tab == "performance":
        assert [m["model"] for m in r.json()["models"]] == [GPT]  # every model ben used
    if tab == "people":
        assert {p["person"]["user_id"] for p in r.json()["people"]} <= {"ben"}


async def test_models_against_each_other_over_time(api, sessions, rows):
    ok = {"status_class": "success", "streamed": False}
    fast = [_row(SONNET, timedelta(days=4), 1, latency_ms=ms, **ok) for ms in (1000, 2000, 3000)]
    await add_rows(sessions, [*fast, _row(GPT, timedelta(days=4), 1, latency_ms=9000, **ok)])
    params = {"scope": "group", "range": "7d"}
    d = (await api.get("/api/web/kpi/performance", params=params)).json()
    lines = d["by_model"]["latency"]
    assert {SONNET, GPT} <= set(lines) and set(d["by_model"]) == {"latency", "ttft", "speed"}
    assert len({len(p) for p in lines.values()}) == 1
    at = [i for i, p in enumerate(lines[GPT]) if p["v"] and p["v"] > 8000]
    assert len(at) == 1 and lines[SONNET][at[0]]["v"] == pytest.approx(2000, rel=0.2)
    only = (await api.get("/api/web/kpi/performance", params={**params, "models": GPT})).json()
    assert set(only["by_model"]["latency"]) == {GPT}
    assert only["latency_p50_ms"] == pytest.approx(9000, rel=0.2)
    assert {SONNET, GPT} <= {m["model"] for m in only["models"]}  # still there to tick


async def test_speed_of_one_person(api, sessions, rows):
    """Two slow requests of ana never count in ben's times, and each of ben's counts once (raw rows and rollups)."""
    ok = {"status_class": "success", "streamed": False}
    ben = [_row(GPT, timedelta(days=4), 1, user_id="ben", latency_ms=ms, **ok) for ms in (100, 100, 100, 5000)]
    ana = [_row(GPT, timedelta(days=4), 1, user_id="ana", latency_ms=90_000, **ok) for _ in range(2)]
    await add_rows(sessions, [*ben, *ana])
    params = {"scope": "group", "range": "7d", "people": "ben", "models": GPT}
    d = (await api.get("/api/web/kpi/performance", params=params)).json()
    assert d["latency_p95_ms"] <= 5000 and max(p["v"] or 0 for p in d["latency_over_time"]) < 1000
