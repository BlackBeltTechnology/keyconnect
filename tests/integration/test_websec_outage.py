"""L2 fail-closed behaviour with parts of the stack down: admin hosts while keyconnect-api hangs or is stopped,
member data while Postgres and redis-kc are down. Restores every service it stops (run it last in a module run).

Tasks 10.64 (X315), 10.63 (X314), 10.65 (X316), 5.68 (X126 admin hosts half).
"""

import subprocess
import time

import httpx
import pytest
from kcstack import COMPOSE, KEYCLOAK_ADMIN, PROXY, ROOT, wait_until
from test_websec_bff import Browser, admin, group, user  # noqa: F401 (fixtures)
from test_websec_gate import KA, PORT, REALM, HostBrowser, admin_api, enrol_totp, form_action, make_user  # noqa: F401

GW = KA.replace("kcadmin.", "gateway.", 1)


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], check=True, cwd=ROOT, capture_output=True)


def logs(since: float, *services: str) -> str:
    out = subprocess.run(
        [*COMPOSE, "logs", "--no-color", "--since", str(int(since)), *services],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    return out.stdout + out.stderr


def healthy(service: str) -> bool:
    out = subprocess.run(
        [*COMPOSE, "ps", "--format", "{{.Health}}", service], capture_output=True, text=True, cwd=ROOT, check=False
    )
    return out.stdout.strip().splitlines() == ["healthy"]


def gate_session(host: str, admin_api) -> HostBrowser:  # noqa: F811
    """An admin with TOTP enrolled and a `__Host-kc-gate` session on `host`."""
    _uid, name, password = make_user(admin_api, admin=True)
    b = HostBrowser()
    r = b.go("GET", f"http://{host}:{PORT}/")
    assert r.status_code == 302 and "/api/web/auth/gate/login" in r.headers["location"], r.text[:200]
    r = b.go("GET", r.headers["location"])
    page = b.go("GET", r.headers["location"])
    answer = b.go("POST", form_action(page.text), data={"username": name, "password": password, "credentialId": ""})
    done = enrol_totp(b, answer)
    cb = b.go("GET", done.headers["location"])
    assert cb.status_code == 302 and "__Host-kc-gate" in b.jar, cb.text[:200]
    return b


def test_authz_hanging_fails_closed_within_the_timeout(admin_api):  # noqa: F811
    """X315: /internal/authz does not answer (api paused) -> error status after Caddy's 10 s, nothing forwarded."""
    b = gate_session(KA, admin_api)
    assert wait_until(lambda: b.go("GET", f"http://{KA}:{PORT}/auth/admin/{REALM}/console/").status_code == 200, 15)
    compose("pause", "keyconnect-api")
    try:
        t0 = time.monotonic()
        r = b.go("GET", f"http://{KA}:{PORT}/auth/admin/{REALM}/console/")
        took = time.monotonic() - t0
    finally:
        compose("unpause", "keyconnect-api")
    assert r.status_code >= 500 and "kc-form" not in r.text and "keycloak" not in r.text.lower(), r.text[:200]
    assert took < 20, took


def test_api_stopped_admin_hosts_refuse_and_model_routes_still_work(admin_api, kc):  # noqa: F811
    """X314 / X126: keyconnect-api stopped -> gateway.<domain>/ui and kcadmin.<domain>/ refused, LiteLLM gets no
    admin-host request; `/v1/responses` keeps working (model routes bypass keyconnect-api)."""
    b = gate_session(GW, admin_api)
    me = kc.user("outage", "g")
    key, _acct = kc.key(me), kc.account("A", me, "g")
    kcb = gate_session(KA, admin_api)
    time.sleep(1.1)
    since = time.time()
    compose("stop", "keyconnect-api")
    try:
        r = b.go("GET", f"http://{GW}:{PORT}/ui")
        rk = kcb.go("GET", f"http://{KA}:{PORT}/auth/admin/{REALM}/console/")
        m = httpx.post(
            f"{PROXY}/v1/responses",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": kc.model, "input": "hi"},
            timeout=30,
        )
    finally:
        compose("start", "keyconnect-api")
        assert wait_until(lambda: healthy("keyconnect-api"), 90)
    assert r.status_code >= 500 or r.status_code == 403, r.status_code
    assert rk.status_code >= 500 or rk.status_code == 403, rk.status_code
    assert m.status_code not in (502, 503, 504) and "x-keyconnect-api" not in m.headers, (m.status_code, m.text[:200])
    seen = logs(since, "litellm", "litellm-b")
    assert "POST /v1/responses" in seen  # served by LiteLLM
    assert "/ui" not in seen


@pytest.fixture
def member_session(user):  # noqa: F811
    b = Browser()
    b.sign_in(user["username"], user["password"])
    assert b.get("/api/web/accounts").status_code == 200
    return b


def keycloak_db_ok(stack) -> bool:
    """A master-realm password grant touches Keycloak's DB: its pool holds dead connections after a Postgres restart."""
    r = httpx.post(
        f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": stack.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
            "password": stack["KC_BOOTSTRAP_ADMIN_PASSWORD"],
        },
    )
    return r.status_code == 200


def test_membership_store_down_is_5xx_without_data(member_session, stack):
    """X316: Postgres and redis-kc unreachable -> 5xx, never a 200 with data."""
    compose("stop", "postgres", "redis-kc")
    try:
        r = member_session.get("/api/web/accounts")
    finally:
        compose("start", "postgres", "redis-kc")
        assert wait_until(lambda: healthy("postgres") and healthy("redis-kc"), 90)
    assert r.status_code >= 500, (r.status_code, r.text[:200])
    assert "accounts" not in r.text.lower() or "error" in r.text.lower()
    assert wait_until(lambda: member_session.get("/api/web/accounts").status_code == 200, 90)
    assert wait_until(lambda: keycloak_db_ok(stack), 90)  # later modules sign in through Keycloak at once
