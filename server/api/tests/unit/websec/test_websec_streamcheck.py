"""`GET /api/public/stream-check` (L1, fix-desktop-reconnecting 2.1): a public event stream of comments only, one
every 2 s for 20 s, the same anti-buffering headers as `/api/app/events`, 6 per minute per client address."""

import time

import pytest
from keyconnect_api.routes import public


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setitem(public.STREAM_CHECK, "interval_s", 0.02)


async def test_stream_check_sends_only_comments_for_the_whole_period(client, fast):
    t0 = time.monotonic()
    r = await client.get("/api/public/stream-check")
    took = time.monotonic() - t0
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache" and r.headers["x-accel-buffering"] == "no"
    lines = [ln for ln in r.text.split("\n") if ln]
    assert len(lines) == public.STREAM_CHECK["count"] == 10
    assert all(ln.startswith(":") for ln in lines), lines  # comments only: no event, no data
    assert took >= 10 * 0.02 * 0.9  # a comment every interval, then the end


async def test_stream_check_seventh_per_minute_gets_429(client, clock, fast):
    for _ in range(6):
        assert (await client.get("/api/public/stream-check")).status_code == 200
    r = await client.get("/api/public/stream-check")
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert "text/event-stream" not in r.headers.get("content-type", "")
    await clock.advance(61)
    assert (await client.get("/api/public/stream-check")).status_code == 200
