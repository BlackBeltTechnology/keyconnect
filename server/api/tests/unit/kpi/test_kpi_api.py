"""KPI API over ASGI with the web principal overridden: scopes, formulas, empty results (tasks 9.8, 9.9, 9.12-9.14,
9.17-9.20, 9.25, 9.29-9.36 at L1)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from keyconnect_api.db.models import Account
from keyconnect_plugin.ledger import keys

from .conftest import NOW, add_rows, ev

T = datetime.fromtimestamp(NOW, UTC)


def ago(**kw) -> datetime:
    return T - timedelta(**kw)


async def get(api, tab: str, **params):
    r = await api.get(f"/api/web/kpi/{tab}", params=params)
    return r.status_code, r.json()


# ------------------------------------------------------------------------------------------------ scopes
async def test_scope_me_ignores_user_param(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=5)) for _ in range(40)])
    await add_rows(sessions, [ev(ts=ago(minutes=5), user_id="ben") for _ in range(90)])
    st, body = await get(api, "overview", scope="me", user="ben")
    assert st == 200 and body["requests"] == 40 and body["top_people"] is None


async def test_member_cannot_read_all_or_another_group(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=5), user_id="olga", group_id="g-data")])
    for params in ({"scope": "all"}, {"scope": "group", "group_id": "g-data"}, {"scope": "all", "group_id": "g-data"}):
        st, body = await get(api, "overview", **params)
        assert st == 403 and "requests" not in body


async def test_bad_scope_and_range_are_400(api):
    for rng in ("2h", "24H", "-1h", "7d;drop"):
        st, body = await get(api, "cost", range=rng)
        assert st == 400 and "1h, 24h, 7d, 30d" in body["error"]["message"]
    st, _ = await get(api, "cost", scope="world")
    assert st == 400


async def test_group_counts_the_group_at_request_time(api, sessions):
    await add_rows(sessions, [ev(ts=ago(days=3)) for _ in range(50)])
    await add_rows(sessions, [ev(ts=ago(days=1), group_id="g-data") for _ in range(10)])
    _, body = await get(api, "people", scope="group", range="7d")
    assert [(p["person"]["user_id"], p["requests"]) for p in body["people"]] == [("ana", 50), ("ben", 0), ("cara", 0)]
    api.as_("olga", "g-data")
    _, body = await get(api, "overview", scope="group", range="7d")
    assert body["requests"] == 10  # Ana's requests made in "data"; People lists current members only
    _, body = await get(api, "people", scope="group", range="7d")
    assert [(p["person"]["user_id"], p["requests"]) for p in body["people"]] == [("dan", 0), ("olga", 0)]


async def test_admin_all_and_group_filter(api, sessions):
    await add_rows(
        sessions,
        [ev(ts=ago(minutes=1), user_id=u, group_id=g) for u, g in [("ana", "g-platform"), ("ben", "g-platform")]]
        + [ev(ts=ago(minutes=1), user_id="cara")]
        + [ev(ts=ago(minutes=1), user_id=u, group_id="g-data") for u in ("olga", "dan")],
    )
    api.as_("root", None, admin=True)
    _, body = await get(api, "people", scope="all")
    assert len(body["people"]) == 5
    _, body = await get(api, "people", scope="all", group_id="g-data")
    assert sorted(p["person"]["user_id"] for p in body["people"]) == ["dan", "olga"]
    st, _ = await get(api, "people", scope="me")
    assert st == 400


async def test_admin_without_group_gets_no_group_for_me(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=1))])
    api.as_("root", None, admin=True)
    st, body = await get(api, "overview", scope="group")
    assert st == 200 and body["meta"]["no_group"] is True and body["requests"] == 0
    _, body = await get(api, "overview", scope="all")
    assert body["requests"] == 1 and body["meta"]["no_group"] is False
    api.as_("root", None, admin=True, state="many")
    st, body = await get(api, "overview", scope="me")
    assert st == 403 and body["error"]["type"] == "keyconnect_group_required"


async def test_empty_results_are_200_with_zeros(api):
    api.as_("root", None, admin=True)
    for tab in ("overview", "cost", "performance", "reliability", "people"):
        st, _ = await get(api, tab, scope="all", range="30d")
        assert st == 200, tab
    _, rel = await get(api, "reliability", scope="all", range="30d")
    assert (rel["errors"], rel["success_rate"], rel["sticky_rate"], rel["errors_over_time"]) == (0, None, None, [])
    _, ppl = await get(api, "people", scope="all", range="30d")
    assert [(p["requests"], p["cost_usd"]) for p in ppl["people"]] == [(0, 0)] * 5  # every member, zero rows
    _, ov = await get(api, "overview", scope="all", range="1h")
    assert (ov["requests"], ov["requests_over_time"], ov["cost_change_pct"]) == (0, [], None)


# ---------------------------------------------------------------------------------------------- formulas
async def test_overview_cost_change_ttft_and_cache_share(api, sessions):
    await add_rows(sessions, [ev(ts=ago(hours=30), cost_list_usd=10)])
    rows = [ev(ts=ago(minutes=10 + i), ttft_ms=100, latency_ms=500) for i in range(18)]
    rows += [ev(ts=ago(minutes=40 + i), ttft_ms=900, latency_ms=500) for i in range(2)]
    rows[0].update(cost_list_usd=15, input_tokens=600, cache_read_tokens=400)
    await add_rows(sessions, rows)
    _, body = await get(api, "overview")
    assert body["cost_change_pct"] == pytest.approx(50)
    assert (body["ttft_p50_ms"], body["ttft_p95_ms"]) == (100, 900)
    assert body["cache_share"] == pytest.approx(0.4)
    assert body["total_tokens"] == 1000 and body["success_rate"] == 1
    pts = body["requests_over_time"]
    assert len(pts) == 97 and pts[0]["partial"] and pts[-1]["partial"] and sum(p["v"] for p in pts) == 20


async def test_zero_previous_cost_gives_null_change(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=5), cost_list_usd=5)])
    _, body = await get(api, "overview")
    assert body["cost_change_pct"] is None and body["cost_usd"] == 5


async def test_cache_hit_rate_counts_requests(api, sessions):
    rows = [ev(ts=ago(minutes=5)) for _ in range(10)]
    for i, n in enumerate([9000, 10, 10, 10]):
        rows[i]["cache_read_tokens"] = n
    rows[0].update(provider_family="anthropic", cost_list_usd=2, cost_estimate=True)
    await add_rows(sessions, rows)
    _, body = await get(api, "cost")
    assert body["cache_hit_rate"] == pytest.approx(0.4)
    assert body["cost_by_provider"] == [{"name": "anthropic", "value": 2.0}]
    assert body["models"][0]["estimate"] is True and body["models"][0]["requests"] == 10


async def test_output_speed_streaming_and_not(api, sessions):
    await add_rows(
        sessions,
        [
            ev(ts=ago(minutes=5), model="m/stream", streamed=True, output_tokens=500, latency_ms=6000, ttft_ms=1000),
            ev(ts=ago(minutes=5), model="m/plain", streamed=False, output_tokens=500, latency_ms=5000),
        ],
    )
    _, body = await get(api, "performance")
    assert {m["model"]: m["output_speed_p50_tps"] for m in body["models"]} == {"m/stream": 100, "m/plain": 100}


async def test_performance_rows_only_for_models_in_range(api, sessions):
    rows = [ev(ts=ago(minutes=5 + i), model="m/one", ttft_ms=200, latency_ms=900) for i in range(30)]
    rows += [ev(ts=ago(minutes=7), model="m/two", ttft_ms=321, latency_ms=800)]
    rows += [ev(ts=ago(hours=25), model="m/three", ttft_ms=50, latency_ms=100)]
    await add_rows(sessions, rows)
    _, body = await get(api, "performance")
    assert [m["model"] for m in body["models"]] == ["m/one", "m/two"]
    assert (body["models"][1]["ttft_p50_ms"], body["models"][1]["ttft_p95_ms"]) == (321, 321)


@pytest.mark.parametrize("range_,bucket", [("1h", 60), ("24h", 900), ("7d", 3600), ("30d", 86400)])
async def test_performance_series_cover_the_range_in_aligned_buckets(api, sessions, range_, bucket):
    """One request in range: every bucket of the range is returned, aligned to the bucket size, and exactly the
    request's bucket carries p50 and p95 (the chart draws it as a point)."""
    at = ago(minutes=20)
    await add_rows(sessions, [ev(ts=at, ttft_ms=2580, latency_ms=3350)])
    _, body = await get(api, "performance", range=range_)
    length = {"1h": 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}[range_]
    for key, value in (("latency_over_time", 3350), ("ttft_over_time", 2580)):
        pts = body[key]
        starts = [datetime.fromisoformat(p["t"].replace("Z", "+00:00")).timestamp() for p in pts]
        assert all(t % bucket == 0 for t in starts)
        assert starts == [starts[0] + i * bucket for i in range(len(pts))]
        assert starts[0] <= NOW - length < starts[0] + bucket and starts[-1] < NOW <= starts[-1] + bucket
        hit = [p for p in pts if p["v"] is not None]
        assert [(p["v"], p["p95"]) for p in hit] == [(value, value)]
        assert starts[pts.index(hit[0])] == (at.timestamp() // bucket) * bucket


async def test_sticky_routing_over_time(api, sessions):
    rows = [ev(ts=ago(minutes=5), sticky=True, pinned=True) for _ in range(3)]
    rows += [ev(ts=ago(minutes=5), sticky=False, pinned=True), ev(ts=ago(hours=3))]
    await add_rows(sessions, rows)
    _, body = await get(api, "reliability")
    vals = [p["v"] for p in body["sticky_over_time"] if p["v"] is not None]
    assert vals == [0.75]  # the bucket without pinned turns has no rate, not 0
    assert len(body["sticky_over_time"]) == 97


async def test_reliability_classes_failover_and_sticky(api, sessions):
    rows = [ev(ts=ago(minutes=5), failover=True) for _ in range(37)]
    rows += [ev(ts=ago(minutes=5), status_class="provider_error", http_status=503) for _ in range(4)]
    rows += [ev(ts=ago(minutes=5), status_class="provider_quota", http_status=429) for _ in range(5)]
    rows += [ev(ts=ago(minutes=5), status_class="keyconnect_no_room", http_status=429) for _ in range(3)]
    rows += [ev(ts=ago(minutes=5), status_class="key_limit", http_status=429) for _ in range(2)]
    await add_rows(sessions, rows)
    _, body = await get(api, "reliability")
    assert (body["errors"], body["failover_count"], body["sticky_rate"]) == (14, 37, None)
    totals = {s["name"]: sum(p["v"] for p in s["points"]) for s in body["errors_over_time"]}
    assert totals == {"key_limit": 2, "keyconnect_no_room": 3, "provider_error": 4, "provider_quota": 5}
    await add_rows(sessions, [ev(ts=ago(minutes=3), sticky=True, pinned=True)])
    _, body = await get(api, "reliability")
    assert body["sticky_rate"] == 1
    await add_rows(sessions, [ev(ts=ago(minutes=3), sticky=False, pinned=True)])
    _, body = await get(api, "reliability")
    assert body["sticky_rate"] == 0.5


async def test_stream_failure_after_chunks_is_one_error(api, sessions):
    await add_rows(sessions, [ev(ts=ago(minutes=5), status_class="provider_error", http_status=500, streamed=True)])
    _, body = await get(api, "reliability")
    assert (body["errors"], body["failover_count"]) == (1, 0)


async def _account(sessions, owner: str, group: str) -> uuid.UUID:
    aid = uuid.uuid4()
    async with sessions() as s, s.begin():
        s.add(
            Account(
                id=aid,
                owner_id=owner,
                group_id=group,
                provider_id="claude",
                provider_version=1,
                family="anthropic",
                plan="subscription_window",
                label=f"{owner} Max",
                provider_account_id=f"{owner}-{aid.hex[:6]}",
                deployment_id=f"dep-{aid.hex[:8]}",
            )
        )
    return aid


async def test_cooldowns_in_group_scope(api, sessions, redis):
    a, b = await _account(sessions, "ana", "g-platform"), await _account(sessions, "ben", "g-platform")
    c = await _account(sessions, "olga", "g-data")
    now_ms = int(NOW * 1000)
    await redis.hset(keys.cooldown(account_id=str(a)), mapping={"until_ms": now_ms + 60_000, "reason": "429"})
    await redis.hset(keys.cooldown(account_id=str(b)), mapping={"until_ms": now_ms - 60_000, "reason": "5xx"})
    await redis.hset(keys.cooldown(account_id=str(c)), mapping={"until_ms": now_ms + 60_000, "reason": "429"})
    _, body = await get(api, "reliability", scope="group")
    assert body["accounts_in_cooldown"] == 1


async def test_used_from_others_is_cost_based(api, sessions):
    rows = [ev(ts=ago(minutes=5)) for _ in range(10)]  # Ana: $10 over 10 requests, $4 of it on Ben's account
    rows[0].update(cost_list_usd=4, source="gift", gift_giver_id="ben")
    rows[1].update(cost_list_usd=6)
    await add_rows(sessions, rows)
    await _account(sessions, "ana", "g-platform")
    _, body = await get(api, "people", scope="group")
    ana = body["people"][0]
    assert ana["cost_usd"] == 10 and ana["requests"] == 10
    assert ana["used_from_others_pct"] == pytest.approx(40)
    assert ana["own_accounts"] == 1 and ana["person"]["name"] == "Ana"
