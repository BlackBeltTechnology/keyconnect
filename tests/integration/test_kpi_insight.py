# ruff: noqa: F811  (fixtures imported from other modules are shadowed by parameters)
"""L2 (WP-kpi): the daily Artificial Analysis fetch on the running stack (tasks 9.27, 9.49, 9.50).

The fetch runs inside keyconnect-api (`in_api`) against the stack's Postgres with the real `insight.run_once`,
the real outbound guard (`outbound.fetch`: policy, 30 s timeout, no redirects) and a fake Artificial Analysis
behind the guard's transport: the resolver answers a public address for artificialanalysis.ai and an
`httpx.MockTransport` plays the endpoint (ok / hang 60 s / 302 to another host) and counts requests per host.
The clock is the `now_ms` the job is called with (the service passes the test-clock-shifted time).
"""

import json

import pytest
from test_kpi_litellm import in_api
from test_kpi_scenarios import psql
from test_kpi_stream import sql
from test_web_session import make_user, signed_in  # noqa: F401 (fixture)

H = 3_600_000
FAKE_AA = """
import asyncio, functools, json, time
import httpx
from keyconnect_api import outbound
from keyconnect_api.identity import store
from keyconnect_api.kpi import insight

ARGS = json.loads(%r)
plan = list(ARGS["behaviours"])
calls = []
PAYLOAD = {"data": [{"slug": "m1", "name": "M1", "evaluations": {"artificial_analysis_intelligence_index": 50},
                     "median_output_tokens_per_second": 80, "median_time_to_first_token_seconds": 0.5,
                     "pricing": {"price_1m_input_tokens": 3, "price_1m_output_tokens": 15}}]}

async def endpoint(req):
    calls.append(req.headers["host"])
    what = plan.pop(0) if plan else "ok"
    if what == "hang":
        await asyncio.sleep(60)
    if what == "redirect":
        return httpx.Response(302, headers={"location": "https://aa-mirror.example/api/v2/language/models"})
    return httpx.Response(200, json=PAYLOAD)

async def resolve(host):
    return ["93.184.215.14"]  # a public address: the guard's address check passes

async def main():
    fetch = functools.partial(outbound.fetch, resolver=resolve, transport=httpx.MockTransport(endpoint))
    sessions = store.sessions()
    out = []
    for at in ARGS["at_ms"]:
        t = time.monotonic()
        ok = await insight.run_once(sessions, ARGS["t0"] + at, "aa-test-key", {"m1": "anthropic/m1"}, fetch)
        async with sessions() as s:
            cached = (await insight.view(s, None))["fetched_at"]
        out.append({"at": at, "ok": ok, "s": round(time.monotonic() - t, 1), "calls": len(calls), "cached": cached})
    print(json.dumps({"steps": out, "hosts": calls}))

asyncio.run(main())
"""


def run(at_ms: list[int], behaviours: list[str] = ()) -> dict:
    t0 = int(sql("select (extract(epoch from now()) * 1000)::bigint")[0][0])
    return in_api(FAKE_AA % json.dumps({"t0": t0, "at_ms": at_ms, "behaviours": list(behaviours)}))


@pytest.fixture(autouse=True)
def fresh_insight():
    """This slot's stack only: no cached copy, no fetch state, before and after (the fake clock writes copies up to
    72 h ahead, which would shadow later tests' copies, e.g. test_web_edges E426)."""
    clean = (
        "delete from settings where key = 'kpi.model_insight'; delete from model_insight; delete from model_insight_map"
    )
    psql(clean, "keyconnect")
    yield
    psql(clean, "keyconnect")


def test_fetched_at_most_once_per_24h_and_never_by_clients(make_user):
    """E359: 72 h of 5-minute checks, success each time -> exactly 3 requests (<= 1 per 24 h); KPI client calls
    trigger no fetch."""
    out = run(list(range(0, 72 * H, 5 * 60_000)))
    assert [s["at"] for s in out["steps"] if s["ok"]] == [0, 24 * H, 48 * H]
    assert out["steps"][-1]["calls"] == 3 and out["hosts"] == ["artificialanalysis.ai"] * 3
    state = sql("select value::text from settings where key = 'kpi.model_insight'")
    rows = sql("select count(*) from model_insight")
    b = signed_in(make_user(is_admin=True))
    for _ in range(5):
        r = b.get("/api/web/kpi/model-insight")
        assert r.status_code == 200
        assert r.json()["attribution"] == "Data from Artificial Analysis"
    assert sql("select value::text from settings where key = 'kpi.model_insight'") == state
    assert sql("select count(*) from model_insight") == rows


def test_hanging_endpoint_aborted_at_30s_cache_kept_retry_after_60_min():
    """X311: AA hangs 60 s on the daily fetch -> aborted at 30 s; the previous copy stays; next attempt >= 60 min."""
    day = 24 * H
    out = run([0, day, day + 59 * 60_000, day + H], ["ok", "hang", "ok"])
    first, hung, early, retry = out["steps"]
    assert first["ok"] and first["cached"]
    assert not hung["ok"] and 29 <= hung["s"] < 40 and hung["calls"] == 2
    assert hung["cached"] == first["cached"]
    assert not early["ok"] and early["calls"] == 2  # 59 min later: no attempt
    assert retry["ok"] and retry["calls"] == 3 and retry["cached"] != first["cached"]


def test_redirect_not_followed_cache_kept_retry_after_60_min():
    """X312: AA answers 302 to another host -> not followed (0 requests to the target); cache kept; retry >= 60 min."""
    day = 24 * H
    out = run([0, day, day + 59 * 60_000, day + H], ["ok", "redirect", "ok"])
    first, redirected, early, retry = out["steps"]
    assert not redirected["ok"] and redirected["cached"] == first["cached"]
    assert "aa-mirror.example" not in out["hosts"] and out["hosts"] == ["artificialanalysis.ai"] * 3
    assert not early["ok"] and early["calls"] == 2
    assert retry["ok"] and retry["calls"] == 3
