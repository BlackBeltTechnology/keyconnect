"""WP-web L2 performance: key revoke reaches both LiteLLM replicas (P401) and the KPI API under 1M rows (P407).
Sign-in, users and groups come from test_web_session's fixtures."""

import statistics
import subprocess
import threading
import time
import uuid

import httpx
from kcstack import COMPOSE, LITELLM, PROXY
from test_web_session import _kpi, _psql, admin, desktop_token, groups, make_user, signed_in  # noqa: F401  (fixtures)


def test_p401_revoked_key_refused_on_both_replicas_within_60s(groups, make_user):  # noqa: F811
    """11.32 (P401): key "laptop" used at 2 requests/s on each of 2 replicas; revoke in the web client; the first
    401 on each replica comes <= 60 s after the click and nothing succeeds after 60 s (2 min window)."""
    b = signed_in(make_user(groups["platform"]))
    csrf = b.csrf()
    r = b.post("/api/web/keys", json={"name": "laptop"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 201, r.text
    created = r.json()
    auth = {"Authorization": f"Bearer {created['secret']}"}
    for url in LITELLM.values():
        assert httpx.get(f"{url}/v1/models", headers=auth).status_code == 200
    log: dict[str, list[tuple[float, int]]] = {r: [] for r in LITELLM}
    stop = threading.Event()

    def load(replica: str) -> None:
        with httpx.Client(timeout=10) as c:
            while not stop.is_set():
                log[replica].append(
                    (time.monotonic(), c.get(f"{LITELLM[replica]}/v1/models", headers=auth).status_code)
                )
                stop.wait(0.5)

    threads = [threading.Thread(target=load, args=(r,)) for r in LITELLM]
    for t in threads:
        t.start()
    time.sleep(5)
    clicked = time.monotonic()
    assert b.request("DELETE", f"/api/web/keys/{created['id']}", headers={"X-CSRF-Token": csrf}).status_code == 204
    time.sleep(75)
    stop.set()
    for t in threads:
        t.join()
    for replica, calls in log.items():
        after = [(t - clicked, s) for t, s in calls if t > clicked]
        first_401 = next(t for t, s in after if s == 401)
        assert first_401 <= 60, (replica, first_401)
        assert [s for t, s in after if t > 60 and s != 401] == [], replica
        assert [s for t, s in after if t > first_401 and s == 200] == [], replica


def test_p402_device_revoke_closes_the_app_stream_within_5_min(groups, make_user):  # noqa: F811
    """11.33 (P402): desktop app with SSE open; the owner revokes the device in the web client; the stream ends
    with `session.revoked` <= 5 min later and no `/api/app/*` call succeeds after that (6 min window)."""
    user = make_user(groups["platform"])
    app = {"Authorization": f"Bearer {desktop_token(user)}", "X-KeyConnect-App": "1.0.0"}
    reg = httpx.put(f"{PROXY}/api/app/device", headers=app, json={"label": "laptop", "app_version": "1.0.0"})
    assert reg.status_code == 200, reg.text
    seen: list[str] = []
    ended: list[float] = []

    def listen() -> None:
        with httpx.stream("GET", f"{PROXY}/api/app/events", headers=app, timeout=httpx.Timeout(10, read=360)) as r:
            assert r.status_code == 200
            for line in r.iter_lines():
                seen.append(line)
        ended.append(time.monotonic())

    t = threading.Thread(target=listen, daemon=True)
    t.start()
    time.sleep(2)
    b = signed_in(user)
    clicked = time.monotonic()
    r = b.request("DELETE", f"/api/web/devices/{reg.json()['device_id']}", headers={"X-CSRF-Token": b.csrf()})
    assert r.status_code == 204, r.text
    t.join(timeout=300 + 30)
    assert ended and ended[0] - clicked <= 300, "stream still open 5 min after revoke"
    assert "event: session.revoked" in seen, seen[-5:]
    for _ in range(5):
        assert httpx.get(f"{PROXY}/api/app/me", headers=app).status_code == 401
        time.sleep(1)


def _reset_api_limit() -> None:
    """The 120 calls per minute of one user are web-security's test, not ours."""
    script = "for _, k in ipairs(redis.call('KEYS', 'kc:api:rate:*')) do redis.call('DEL', k) end"
    subprocess.run(
        [*COMPOSE, "exec", "-T", "redis-kc", "redis-cli", "EVAL", script, "0"], check=True, capture_output=True
    )


def _page(b, name: str, **q) -> httpx.Response:
    """A KPI page; the 503 "try again in a moment" while the session's tokens are renewed is followed, as told."""
    r = _kpi(b, name, **q)
    if r.status_code == 503 and r.headers.get("retry-after") == "1":
        time.sleep(1)
        r = _kpi(b, name, **q)
    return r


def test_p407_kpi_overview_p95_under_500ms_with_1m_rows(groups, make_user):  # noqa: F811
    """11.34 (P407): 1,000,000 request_events in the group over 30 days; repeated Overview loads (My group,
    30d): KPI API p95 < 500 ms."""
    user = make_user(groups["data"])
    b = signed_in(user)
    tag = uuid.uuid4().hex[:8]
    _psql(
        "keyconnect",
        "INSERT INTO request_events (request_id, ts, user_id, group_id, source, model, dialect, status_class,"
        " origin, http_status, cost_list_usd, streamed, input_tokens, output_tokens, cache_read_tokens,"
        " cost_estimate, failover, sticky, ttft_ms, latency_ms) SELECT"
        f" '{tag}-' || i, now() - (i * interval '2.5 seconds'), CASE WHEN i % 7 = 0 THEN '{user['id']}'"
        f" ELSE 'peer-' || (i % 25) END, '{groups['data']}', 'own',"
        " (ARRAY['anthropic/claude-sonnet-4-5','openai/gpt-5','google/gemini-2.5-pro'])[1 + i % 3], 'openai',"
        " CASE WHEN i % 50 = 0 THEN 'provider_error' ELSE 'success' END, 'provider', 200, 0.01, false,"
        " 900, 300, 100, false, false, false, 200 + i % 500, 1000 + i % 3000"
        " FROM generate_series(1, 1000000) AS i",
    )
    _psql("keyconnect", "ANALYZE request_events")
    try:
        b.http.timeout = httpx.Timeout(300)  # the first (cold) call is not measured
        assert _page(b, "overview", scope="group", range="30d").json()["requests"] == 1_000_000
        took: list[float] = []
        for _ in range(100):  # under the 120 calls per minute per user API limit
            t = time.monotonic()
            r = _page(b, "overview", scope="group", range="30d")
            took.append((time.monotonic() - t) * 1000)
            assert r.status_code == 200, r.text
            if sum(ms >= 500 for ms in took) > 5:  # more than 5 % of 100 over budget: p95 cannot pass
                break
        p95 = statistics.quantiles(took, n=20)[-1] if len(took) > 1 else took[0]
        assert p95 < 500, f"p95 {p95:.0f} ms over {[round(ms) for ms in took]}"
        # the metrics pages of today, plain and with one busy person ticked: 40,000 requests (12.10, 12.13)
        base = {"scope": "group", "range": "30d"}
        slow = {}
        for name in ("usage", "performance", "reliability", "accounts", "people", "filters"):
            for people in (None, "peer-1"):
                q = base | ({"people": people} if people else {})
                _reset_api_limit()
                assert _page(b, name, **q).status_code == 200  # cold, not measured
                took = []
                for _ in range(60):
                    t = time.monotonic()
                    assert _page(b, name, **q).status_code == 200
                    took.append((time.monotonic() - t) * 1000)
                p95 = statistics.quantiles(took, n=20)[-1]
                print(f"KPI {name} people={bool(people)} p95={p95:.0f} median={statistics.median(took):.0f}")
                if p95 >= 500:
                    slow[f"{name} people={bool(people)}"] = round(p95)
        # three of them read 120,000 raw rows at once: no budget, only reported
        _reset_api_limit()
        t = time.monotonic()
        assert _page(b, "performance", **base, people="peer-1,peer-2,peer-3").status_code == 200
        print(f"KPI performance three people: {(time.monotonic() - t) * 1000:.0f}")
        assert not slow, slow
    finally:
        _psql("keyconnect", f"DELETE FROM request_events WHERE request_id LIKE '{tag}-%'")
