"""L2 operator alerts: keyconnect-api posts to the configured webhook (capture in `websec_compose.yaml`; skipped
without it). Incidents are seeded with `psql` (catalog age, account states), failed admin
sign-ins are real ones (keyconnect-api reads the events Keycloak stores), the backup job is run with a broken recipient.

Tasks 10.49 (E3016), 10.74 (X325), 10.75 (X326), 10.76 (X327), 10.80 (X332), 10.81 (X333).
"""

import itertools
import subprocess
import time
import uuid

import httpx
import pytest
import redis
from kcstack import COMPOSE, REDIS_KC_PORT, ROOT, wait_until
from test_sync_events import admin_client
from test_websec_bff import reset_signin_limit
from test_websec_gate import DOMAIN, GW, PORT, HostBrowser, form_action

COMPOSE_W = [*COMPOSE[:-2], "-f", str(ROOT / "tests/integration/websec_compose.yaml"), *COMPOSE[-2:]]
TICK = 2  # KEYCONNECT_ALERT_INTERVAL_S in the overlay


def sql(query: str) -> list[str]:
    out = subprocess.run(
        [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "keyconnect", "-tA", "-c", query],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    return [line for line in out.stdout.splitlines() if line]


class Hook:
    def __init__(self, base: str):
        self.http = httpx.Client(base_url=base, timeout=10)

    def posts(self, incident: str | None = None) -> list[dict]:
        ps = self.http.get("/_posts").json()
        return [p for p in ps if incident is None or p["body"]["incident"] == incident]

    def status(self, code: int) -> None:
        self.http.post(f"/_status?code={code}").raise_for_status()

    def reset(self) -> None:
        self.http.post("/_reset").raise_for_status()


@pytest.fixture(scope="module")
def hook(stack):
    out = subprocess.run(
        [*COMPOSE_W, "port", "websec-hook", "9100"], capture_output=True, text=True, cwd=ROOT, check=False
    )
    if out.returncode or not out.stdout.strip():
        pytest.skip("websec-hook not running: start the stack with tests/integration/websec_compose.yaml")
    h = Hook("http://" + out.stdout.strip().splitlines()[0])
    return h


BURST_KEY = "kc:api:alerts:gate_login_errors"  # the api's sliding window of kc-gate LOGIN_ERRORs (keeps 1 h)


def reset_state(hook: Hook, stack) -> None:
    # a new client each time: the admin token lives one minute
    admin_client(stack).delete("/events").raise_for_status()  # else the next tick counts earlier tests' failed sign-ins
    sql("delete from operator_alerts")
    with redis.Redis(port=REDIS_KC_PORT) as r:
        r.delete(BURST_KEY)  # else a re-run within the hour counts the previous run's login errors
    hook.reset()


@pytest.fixture
def clean(hook, stack):
    reset_state(hook, stack)
    yield hook
    reset_state(hook, stack)


def quiet(seconds: float = 3 * TICK) -> None:
    time.sleep(seconds)


def catalog_aged(minutes: int) -> None:
    """Every accepted models.dev download is `minutes` old (one is added when the stack never accepted one)."""
    where = "source = 'models.dev' and accepted"
    if sql(f"select count(*) from catalog_versions where {where}") == ["0"]:
        sql(
            "insert into catalog_versions (source, sha256, model_count, accepted, accept_next_used)"
            " values ('models.dev', repeat('0', 64), 1, true, false)"
        )
    sql(f"update catalog_versions set fetched_at = now() - interval '{minutes} minutes' where {where}")


# 10.75 (5 h 59 m: no alert) then the spec's 6 h 1 m (one alert), held (no repeat), refreshed (one resolved)
def test_stale_catalog_once_then_resolved(clean):
    catalog_aged(5 * 60 + 59)
    quiet()
    assert clean.posts() == []
    catalog_aged(6 * 60 + 1)
    wait_until(lambda: clean.posts("catalog_stale"), timeout=20)
    quiet()
    catalog_aged(0)
    wait_until(lambda: len(clean.posts("catalog_stale")) == 2, timeout=20)
    quiet()
    ps = clean.posts("catalog_stale")
    assert [p["body"]["title"] for p in ps] == ["Model catalog is stale", "Resolved: Model catalog is stale"]
    assert ps[0]["query"] == "token=hook-token"


# 10.80: webhook 500 -> 4 POSTs with increasing gaps, then nothing more for this incident
def test_failed_webhook_retried_three_times(clean):
    clean.status(500)
    catalog_aged(7 * 60)
    wait_until(lambda: len(clean.posts()) >= 4, timeout=30)
    quiet(4 * TICK)
    ps = clean.posts()
    assert len(ps) == 4
    gaps = [b["at"] - a["at"] for a, b in itertools.pairwise(ps)]
    assert gaps == sorted(gaps), gaps
    catalog_aged(0)


@pytest.fixture
def accounts(clean):
    if sql("select count(*) from accounts where status <> 'disconnected'") != ["0"]:
        pytest.skip("stack already has connected accounts")
    sql(
        "insert into users (id, username, display_name, status, notification_prefs)"
        " values ('u-websec-alert', 'u-websec-alert', 'Alert', 'active', '{}') on conflict do nothing"
    )
    ids = [str(uuid.uuid4()) for _ in range(10)]
    values = ",".join(
        f"('{i}', 'u-websec-alert', 'p', 1, 'claude', 'subscription_window', 'a{n}', 'websec-alert-{n}', 'paused',"
        " false, false, '[]', false, false)"
        for n, i in enumerate(ids)
    )
    sql(
        "insert into accounts (id, owner_id, provider_id, provider_version, family, plan, label, provider_account_id,"
        f" status, admin_disabled, admin_removed, models, sharing_enabled, leftovers_enabled) values {values}"
    )
    yield ids
    sql("delete from accounts where owner_id = 'u-websec-alert'")


def failing(ids: list[str]) -> None:
    sql("update accounts set status = 'paused' where owner_id = 'u-websec-alert'")
    if ids:
        sql("update accounts set status = 'refresh_failing' where id in (" + ",".join(f"'{i}'" for i in ids) + ")")


# 10.74 (20%: none; 30%: one naming 30%), 10.81 (held, recovered: exactly one alert and one resolved)
def test_refresh_failure_rate(clean, accounts):
    failing(accounts[:2])
    quiet()
    assert clean.posts("refresh_failure_rate") == []
    failing(accounts[:3])
    wait_until(lambda: clean.posts("refresh_failure_rate"), timeout=20)
    quiet()  # held: no repeat
    failing([])
    wait_until(lambda: len(clean.posts("refresh_failure_rate")) == 2, timeout=20)
    quiet()
    ps = clean.posts("refresh_failure_rate")
    assert [p["body"]["status"] for p in ps] == ["open", "resolved"]
    assert "30%" in ps[0]["body"]["title"]


def failed_sign_ins(start: str, n: int) -> None:
    """`n` wrong passwords (unknown people, so no account is locked) on the login page behind `start`."""
    for _ in range(n):
        reset_signin_limit()
        b = HostBrowser()
        r = b.go("GET", b.go("GET", start).headers["location"]) if start.endswith("/ui/") else b.go("GET", start)
        page = b.go("GET", r.headers["location"])
        who = {"username": f"nobody-{uuid.uuid4().hex[:8]}", "password": "wrong", "credentialId": ""}
        r = b.go("POST", form_action(page.text), data=who)
        assert r.status_code == 200 and "kc-form-login" in r.text, r.text[:300]


# 10.49 with real sign-ins (the 4:59 and 5:01 windows are L1): 10.75 kc-web errors: 0; 9 at the admin host: 0; the
# 10th: 1; resolved once 5 minutes are quiet
def test_gate_login_error_burst(clean, clock):
    failed_sign_ins(f"http://{DOMAIN}:{PORT}/api/web/auth/login", 10)
    failed_sign_ins(f"http://{GW}:{PORT}/ui/", 9)
    quiet()
    assert clean.posts() == []
    failed_sign_ins(f"http://{GW}:{PORT}/ui/", 1)
    assert wait_until(lambda: clean.posts("gate_login_errors"), timeout=20)
    quiet()  # held: no repeat
    clock.advance(5 * 60 + 5)
    assert wait_until(lambda: len(clean.posts("gate_login_errors")) == 2, timeout=20)
    ps = clean.posts("gate_login_errors")
    assert [p["body"]["title"] for p in ps] == ["Admin host sign-in failures", "Resolved: Admin host sign-in failures"]


# 10.76: the backup job exits non-zero -> one backup-failure alert
def test_backup_failure_alert(clean):
    r = subprocess.run(
        [*COMPOSE_W, "run", "--rm", "--no-deps", "-e", "BACKUP_AGE_RECIPIENT=not-a-recipient", "backup", "now"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert r.returncode != 0
    wait_until(lambda: clean.posts("backup_failure"), timeout=20)
    quiet()
    ps = clean.posts("backup_failure")
    assert len(ps) == 1 and ps[0]["body"]["title"] == "Backup failed"
