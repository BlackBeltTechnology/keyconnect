"""Operator alerts (web-security "Operator alerts go to a configurable webhook"): evaluation, burst window,
one alert + one resolved per incident, webhook retries. L2 twins: tests/integration/test_websec_alerts.py."""

import time
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from keyconnect_api import settings as settings_mod
from keyconnect_api.db import models
from keyconnect_api.security import alerts

WEBHOOK = "https://hooks.example/alerts?token=t0k"


class Hook:
    def __init__(self, status: int = 200):
        self.status, self.posts, self.sleeps = status, [], []

    async def post(self, url, body):
        self.posts.append((url, body))
        return self.status

    async def sleep(self, s):
        self.sleeps.append(s)


@pytest.fixture
async def art(rt, monkeypatch):
    monkeypatch.setenv("KEYCONNECT_ALERT_WEBHOOK_URL", WEBHOOK)
    rt.settings = settings_mod.load()
    return rt


async def catalog_at(db, at: datetime) -> None:
    async with db() as s, s.begin():
        s.add(models.CatalogVersion(source="models.dev", sha256="0" * 64, model_count=1, accepted=True, fetched_at=at))


async def accounts(ws, db, n: int, failing: int) -> list:
    await ws.add_user(db)
    ids = []
    async with db() as s, s.begin():
        for i in range(n):
            a = models.Account(
                owner_id="u-ana",
                provider_id="p",
                provider_version=1,
                family="claude",
                plan="subscription_window",
                label=f"a{i}",
                provider_account_id=f"acc{i}",
                status="refresh_failing" if i < failing else "active",
            )
            s.add(a)
            await s.flush()
            ids.append(a.id)
    return ids


async def set_status(db, account_id, status: str) -> None:
    async with db() as s, s.begin():
        await s.execute(sa.update(models.Account).where(models.Account.id == account_id).values(status=status))


def titles(hook: Hook) -> list[str]:
    return [b["title"] for _, b in hook.posts]


# 10.75 (5 h 59 m: no alert), spec "Stale catalog alert" (6 h 1 m: one alert), 10.80/"Long outage alerts once"
async def test_stale_catalog_alerts_once_and_resolves(art):
    hook = Hook()
    await catalog_at(art.db, datetime.now(UTC) - timedelta(hours=5, minutes=59))
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []
    await catalog_at(art.db, datetime.now(UTC) - timedelta(hours=6, minutes=1))  # older row: nothing changes
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []

    async with art.db() as s, s.begin():
        await s.execute(sa.delete(models.CatalogVersion))
    await catalog_at(art.db, datetime.now(UTC) - timedelta(hours=6, minutes=1))
    for _ in range(3):  # the outage holds for 3 ticks: no repeat
        await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Model catalog is stale"]
    assert hook.posts[0][0] == WEBHOOK

    await catalog_at(art.db, datetime.now(UTC))  # refreshed
    await alerts.tick(hook.post, hook.sleep)
    await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Model catalog is stale", "Resolved: Model catalog is stale"]
    assert [b["status"] for _, b in hook.posts] == ["open", "resolved"]


async def test_stale_catalog_follows_the_test_clock(art, clock):
    hook = Hook()
    await catalog_at(art.db, datetime.now(UTC))
    await clock.advance(6 * 3600 + 60)
    await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Model catalog is stale"]


async def test_no_catalog_ever_accepted_is_left_to_the_first_run_alert(art):
    hook = Hook()
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []


# 10.74 (20%: none, 30%: one alert naming 30%), 10.81 (held, recovered: exactly one alert + one resolved)
async def test_refresh_failure_rate(art, ws):
    hook = Hook()
    ids = await accounts(ws, art.db, 10, failing=2)
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []
    await set_status(art.db, ids[2], "refresh_failing")
    for _ in range(3):
        await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Account refresh failures: 30% of connected accounts"]
    assert hook.posts[0][1]["detail"] == {"rate_pct": 30, "failing": 3, "connected": 10}
    for i in ids[:3]:
        await set_status(art.db, i, "active")
    await alerts.tick(hook.post, hook.sleep)
    await alerts.tick(hook.post, hook.sleep)
    assert [b["status"] for _, b in hook.posts] == ["open", "resolved"]


async def test_disconnected_accounts_do_not_count(art, ws):
    hook = Hook()
    ids = await accounts(ws, art.db, 10, failing=3)
    for i in ids[3:]:
        await set_status(art.db, i, "disconnected")  # 3 of 3 connected failing
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts[0][1]["detail"]["rate_pct"] == 100


# 10.49 (a) 9 in 5 min: none; (b) 10 in 4:59: one; (c) 10 over 5:01: none; 10.75 kc-web errors: none
@pytest.mark.parametrize(
    ("client", "n", "span_s", "expected"),
    [("kc-gate", 9, 240, 0), ("kc-gate", 10, 299, 1), ("kc-gate", 10, 301, 0), ("kc-web", 10, 60, 0)],
)
async def test_gate_login_error_burst(art, client, n, span_s, expected):
    hook = Hook()
    t0 = int(time.time() * 1000) - 3_600_000
    for i in range(n):
        await alerts.login_error(client, t0 + round(i * span_s * 1000 / (n - 1)))
    await alerts.send_pending(hook.post, hook.sleep)
    assert len(hook.posts) == expected
    if expected:
        assert hook.posts[0][1]["title"] == "Admin host sign-in failures"
        await alerts.tick(hook.post, hook.sleep)  # the last 5 minutes are quiet: resolved once
        await alerts.tick(hook.post, hook.sleep)
        assert [b["status"] for _, b in hook.posts] == ["open", "resolved"]


async def test_burst_stays_open_while_errors_continue(art):
    hook = Hook()
    now = int(time.time() * 1000)
    for i in range(12):
        await alerts.login_error("kc-gate", now - 60_000 + i * 1000)
    await alerts.tick(hook.post, hook.sleep)
    await alerts.tick(hook.post, hook.sleep)
    assert [b["status"] for _, b in hook.posts] == ["open"]


# 10.80: webhook 500 -> 4 POSTs (1 + 3 retries) with increasing gaps, then no more for this incident
async def test_failed_webhook_is_retried_three_times_then_dropped(art):
    hook = Hook(status=500)
    await catalog_at(art.db, datetime.now(UTC) - timedelta(hours=7))
    await alerts.tick(hook.post, hook.sleep)
    assert len(hook.posts) == 4
    assert hook.sleeps == sorted(hook.sleeps) and len(set(hook.sleeps)) == 3
    await alerts.tick(hook.post, hook.sleep)
    assert len(hook.posts) == 4


async def test_retry_succeeds_on_second_attempt(art):
    calls = []

    async def flaky(url, body):
        calls.append(body)
        return 500 if len(calls) == 1 else 204

    hook = Hook()
    await catalog_at(art.db, datetime.now(UTC) - timedelta(hours=7))
    await alerts.tick(flaky, hook.sleep)
    assert len(calls) == 2 and hook.sleeps == [alerts.BACKOFF_S[0]]


async def test_other_wps_incidents_are_sent_and_one_replica_ticks(art):
    hook = Hook()
    async with art.db() as s, s.begin():
        await alerts.open_incident(s, "backup_failure", {"exit": 1})
        await alerts.open_incident(s, "backup_failure", {"exit": 2})  # still open: no second row
    await art.redis.set(alerts.LOCK_KEY, "other-replica")
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []
    await art.redis.delete(alerts.LOCK_KEY)
    await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Backup failed"] and hook.posts[0][1]["detail"] == {"exit": 1}


async def test_no_webhook_configured_sends_nothing(rt):
    hook = Hook()
    async with rt.db() as s, s.begin():
        await alerts.open_incident(s, "backup_failure", {})
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []
