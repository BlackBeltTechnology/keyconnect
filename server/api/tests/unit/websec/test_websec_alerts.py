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


def login_errors(keycloak, client: str, times_ms: list[int]) -> None:
    """Failed sign-ins as Keycloak stores them (realm `eventsEnabled`, `LOGIN_ERROR`)."""
    for t in times_ms:
        keycloak.events.append({"id": f"e{len(keycloak.events)}", "time": t, "type": "LOGIN_ERROR", "clientId": client})


# 10.49 (a) 9 in 5 min: none; (b) 10 in 4:59: one; (c) 10 over 5:01: none; 10.75 kc-web errors: none
@pytest.mark.parametrize(
    ("client", "n", "span_s", "expected"),
    [("kc-gate", 9, 240, 0), ("kc-gate", 10, 299, 1), ("kc-gate", 10, 301, 0), ("kc-web", 10, 60, 0)],
)
async def test_gate_login_error_burst(art, keycloak, client, n, span_s, expected):
    hook = Hook()
    t0 = int(time.time() * 1000) - 30 * 60_000
    login_errors(keycloak, client, [t0 + round(i * span_s * 1000 / (n - 1)) for i in range(n)])
    for _ in range(3):  # Keycloak keeps the events: later ticks read the same ones again and count none twice
        await alerts.tick(hook.post, hook.sleep)
    # the last 5 minutes are quiet, so the burst is told once and resolved once
    assert [b["status"] for _, b in hook.posts] == ["open", "resolved"][: 2 * expected]
    if expected:
        assert hook.posts[0][1]["title"] == "Admin host sign-in failures"


async def test_burst_grows_over_several_ticks(art, keycloak):
    """9 failures over several ticks are no burst however often they are read; the 10th is."""
    hook = Hook()
    now = int(time.time() * 1000)
    login_errors(keycloak, "kc-gate", [now - 60_000 + i * 1000 for i in range(9)])
    for _ in range(3):
        await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []
    login_errors(keycloak, "kc-gate", [now])
    await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Admin host sign-in failures"]


async def test_burst_stays_open_while_errors_continue(art, keycloak):
    hook = Hook()
    now = int(time.time() * 1000)
    login_errors(keycloak, "kc-gate", [now - 60_000 + i * 1000 for i in range(12)])
    await alerts.tick(hook.post, hook.sleep)
    await alerts.tick(hook.post, hook.sleep)
    assert [b["status"] for _, b in hook.posts] == ["open"]


async def test_burst_larger_than_one_read(art, keycloak):
    hook = Hook()
    now = int(time.time() * 1000)
    login_errors(keycloak, "kc-gate", [now - 60_000 + i * 100 for i in range(500)])
    await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Admin host sign-in failures"]


async def test_events_of_long_ago_are_not_alerted(art, keycloak):
    """Keycloak keeps events for 30 days: a first start (or an upgrade) says nothing about an old burst."""
    hook = Hook()
    t0 = int(time.time() * 1000) - 2 * 3_600_000
    login_errors(keycloak, "kc-gate", [t0 + i * 1000 for i in range(20)])
    await alerts.tick(hook.post, hook.sleep)
    assert hook.posts == []


@pytest.mark.parametrize("broken", ["down", "forbidden"])
async def test_unreadable_events_do_not_stop_the_other_alerts(art, keycloak, caplog, broken):
    """Keycloak down, or `kc-sessions` without `view-events` (realm not synced yet): logged, the tick goes on, and
    the failures are counted once Keycloak answers again."""
    hook = Hook()
    now = int(time.time() * 1000)
    login_errors(keycloak, "kc-gate", [now - 60_000 + i * 1000 for i in range(10)])
    await catalog_at(art.db, datetime.now(UTC) - timedelta(hours=7))
    keycloak.down, keycloak.events_status = broken == "down", 403 if broken == "forbidden" else 200
    await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Model catalog is stale"]
    assert "sign-in failures not read" in caplog.text
    keycloak.down, keycloak.events_status = False, 200
    await alerts.tick(hook.post, hook.sleep)
    assert titles(hook) == ["Model catalog is stale", "Admin host sign-in failures"]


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


# ---- D30: sign-ins shared with all groups ("Many sign-ins end at once", "One more ends while ...")
async def shared_accounts(db, *labels: str) -> list:
    async with db() as s, s.begin():
        rows = [
            models.Account(
                shared_all=True,
                provider_id="claude",
                provider_version=1,
                family="anthropic",
                plan="subscription_window",
                label=x,
                provider_account_id=x,
                status="needs_login",
            )
            for x in labels
        ]
        s.add_all(rows)
        await s.flush()
        return [a.id for a in rows]


@pytest.fixture
def outbox(art, monkeypatch):
    sent = []

    async def send(settings, to, subject, body):
        sent.append((to, subject, body))
        return outbox_ok[0]

    outbox_ok = [True]
    monkeypatch.setattr(alerts.mail, "configured", lambda s: True)
    monkeypatch.setattr(alerts.mail, "send", send)
    sent_box = type("Box", (list,), {})()
    sent_box.sent, sent_box.ok = sent, outbox_ok
    return sent_box


async def test_shared_accounts_signed_out_one_message_for_all(art, ws, outbox):
    hook = Hook()
    await ws.add_user(art.db, "u-boss", admin=True)
    await ws.add_user(art.db, "u-sue", admin=True)
    await ws.add_user(art.db, "u-ana")  # no admin: not told
    ids = await shared_accounts(art.db, *[f"Company {i}" for i in range(10)])
    for _ in range(3):
        await alerts.tick(hook.post, hook.sleep)
    assert sorted(to for to, _, _ in outbox.sent) == ["u-boss@example.com", "u-sue@example.com"]
    assert outbox.sent[0][1] == "KeyConnect: 10 shared accounts are signed out" and "- Company 9" in outbox.sent[0][2]
    shared_posts = [b for _, b in hook.posts if b["incident"] == "shared_signed_out"]
    assert len(shared_posts) == 1 and len(shared_posts[0]["detail"]["accounts"]) == 10
    assert "mailed" not in shared_posts[0]["detail"]

    await shared_accounts(art.db, "Company late")  # one more: told once more, naming all
    for _ in range(2):
        await alerts.tick(hook.post, hook.sleep)
    assert len(outbox.sent) == 4 and "11 shared accounts" in outbox.sent[-1][1]
    await set_status(art.db, ids[0], "active")  # one fixed: no message
    await alerts.tick(hook.post, hook.sleep)
    assert len(outbox.sent) == 4
    await set_status(art.db, ids[0], "needs_login")  # signed out again: told again
    await alerts.tick(hook.post, hook.sleep)
    assert len(outbox.sent) == 6


async def test_shared_signed_out_mail_is_tried_again_when_nobody_was_reached(art, ws, outbox):
    await ws.add_user(art.db, "u-boss", admin=True)
    await shared_accounts(art.db, "Company Claude")
    outbox.ok[0] = False
    await alerts.tick(Hook().post, Hook().sleep)
    outbox.ok[0] = True
    await alerts.tick(Hook().post, Hook().sleep)
    await alerts.tick(Hook().post, Hook().sleep)
    assert len(outbox.sent) == 2 and outbox.sent[-1][1] == "KeyConnect: a shared account is signed out"
