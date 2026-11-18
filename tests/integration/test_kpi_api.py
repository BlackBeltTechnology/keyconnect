# ruff: noqa: F811  (fixtures imported from test_websec_bff are shadowed by parameters)
"""L2 (WP-kpi): the KPI API through Caddy with a real BFF session (Keycloak sign-in), rows seeded in
`request_events`. Tasks 9.3 (401s), 9.8 (scope me ignores a user parameter), 9.9 (group at request time),
9.38 (p95 < 500 ms, 1M rows, scope group, 30d), 9.51 (Keycloak down, session still valid).
"""

import os
import statistics
import subprocess
import time
import uuid
from collections import defaultdict

import httpx
import pytest
import redis
from kcstack import COMPOSE, PROXY, REDIS_KC_PORT, ROOT, wait_until
from test_kpi_stream import sql
from test_websec_bff import SESSION, Browser, admin, group, user  # noqa: F401 (fixtures)


def seed(user_id: str, group_id: str, n: int, minutes_ago: int = 5, **cols) -> None:
    extra = "".join(f", {k}" for k in cols)
    vals = "".join(f", {v!r}" if not isinstance(v, bool) else f", {str(v).lower()}" for v in cols.values())
    sql(
        "insert into request_events (request_id, ts, user_id, group_id, source, model, dialect, status_class, origin,"
        f" http_status, input_tokens, output_tokens, cache_read_tokens, cost_list_usd, cost_estimate, failover,"
        f" sticky, streamed{extra}) select 'l2-' || md5(random()::text || g), now() - interval '{minutes_ago} minutes',"
        f" '{user_id}', '{group_id}', 'own', 'anthropic/claude-sonnet-4-5', 'messages', 'success', 'none', 200,"
        f" 100, 10, 0, 0.01, false, false, false, false{vals} from generate_series(1, {n}) g"
    )


@pytest.fixture
def signed_in(user) -> Browser:
    b = Browser()
    b.sign_in(user["username"], user["password"])
    return b


def kpi(b: Browser, tab: str, **params) -> httpx.Response:
    return b.get(f"/api/web/kpi/{tab}", params=params)


def test_unauthenticated_calls_get_401_and_no_data(signed_in, user, clock):
    forged = httpx.get(f"{PROXY}/api/web/kpi/overview", headers={"Cookie": f"{SESSION}=forged-{uuid.uuid4().hex}"})
    bearer = httpx.get(f"{PROXY}/api/web/kpi/overview", headers={"Authorization": "Bearer not-a-web-session"})
    clock.advance(8 * 3600 + 60)
    idle = kpi(signed_in, "overview")
    for r in (forged, bearer, idle):
        assert r.status_code == 401, r.text
        assert "requests" not in r.text and "cost_usd" not in r.text


def test_scope_me_ignores_user_param(signed_in, user):
    gid = user["group"][0]
    other = f"l2-ben-{uuid.uuid4().hex[:6]}"
    seed(user["id"], gid, 40)
    seed(other, gid, 90)
    r = kpi(signed_in, "overview", scope="me", user=other)
    assert r.status_code == 200, r.text
    assert r.json()["requests"] == 40
    assert r.json()["top_people"] is None


def test_group_counts_requests_at_request_time(signed_in, user):
    gid = user["group"][0]
    seed(user["id"], gid, 50, minutes_ago=3 * 1440)
    seed(user["id"], f"other-{uuid.uuid4().hex[:6]}", 10, minutes_ago=1440)
    people = kpi(signed_in, "people", scope="group", range="7d").json()["people"]
    assert [(p["person"]["user_id"], p["requests"]) for p in people if p["person"]["user_id"] == user["id"]] == [
        (user["id"], 50)
    ]


def test_keycloak_down_session_still_reads(signed_in, user):
    subprocess.run([*COMPOSE, "stop", "keycloak"], check=True, capture_output=True, cwd=ROOT)
    try:
        r = kpi(signed_in, "overview", scope="me")
        assert r.status_code == 200, r.text
    finally:
        subprocess.run([*COMPOSE, "start", "keycloak"], check=True, capture_output=True, cwd=ROOT)
        assert wait_until(lambda: httpx.get(f"{PROXY}/auth/realms/keyconnect").status_code == 200, timeout=180)


@pytest.mark.skipif(os.environ.get("KC_PERF") != "1", reason="1M-row load: KC_PERF=1 (minutes on a loaded VM)")
def test_group_30d_p95_under_500ms_with_1m_rows(signed_in, user):
    gid = user["group"][0]
    sql(
        "insert into request_events (request_id, ts, user_id, group_id, source, model, provider_family, dialect,"
        " status_class, origin, http_status, input_tokens, output_tokens, cache_read_tokens, cost_list_usd,"
        " ttft_ms, latency_ms, streamed, cost_estimate, failover, sticky)"
        " select 'p-' || g || '-' || md5(random()::text), now() - (random() * interval '30 days'),"
        f" 'perf-' || (g % 20), '{gid}', 'own', 'm/' || (g % 12), 'fam' || (g % 4), 'messages',"
        " case when g % 50 = 0 then 'provider_quota' else 'success' end, 'none', 200, 1000, 200, g % 300,"
        " 0.01, 100 + g % 900, 1000 + g % 5000, g % 2 = 0, false, g % 97 = 0, g % 13 = 0"
        " from generate_series(1, 1000000) g"
    )
    sql("analyze request_events")
    try:
        rkc = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)
        times, per_tab = [], defaultdict(list)
        for i in range(200):
            tab = ("overview", "cost", "performance", "reliability", "people")[i % 5]
            for k in rkc.scan_iter("kc:api:rate:api:*"):  # the per-user API rate limit is websec's test, not P311
                rkc.delete(k)
            t = time.perf_counter()
            r = kpi(signed_in, tab, scope="group", range="30d")
            times.append(time.perf_counter() - t)
            per_tab[tab].append(times[-1])
            assert r.status_code == 200, r.text
        p95 = statistics.quantiles(times, n=20)[-1]
        print({k: f"{statistics.quantiles(v, n=20)[-1] * 1000:.0f} ms" for k, v in per_tab.items()})
        assert p95 < 0.5, f"p95 {p95 * 1000:.0f} ms"
    finally:
        sql(f"delete from request_events where group_id = '{gid}'")
