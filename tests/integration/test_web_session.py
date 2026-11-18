"""WP-web L2 with a real BFF session (sign-in through Keycloak via Caddy): old API path, devices, keys,
the API access server address and the KPI scope rules the metrics header relies on.

Sign-in, cookies and the desktop token reuse WP-websec's helpers (`test_websec_bff.Browser`, `desktop_token`).
"""

import subprocess
import uuid
from urllib.parse import urlsplit

import httpx
import pytest
import redis
from kcstack import COMPOSE, KEYCLOAK_ADMIN, PROXY, REDIS_KC_PORT, wait_until
from test_websec_bff import Browser, admin, desktop_token  # noqa: F401  (admin is a fixture)

KPI_TABS = ("overview", "cost", "performance", "reliability", "accounts")


@pytest.fixture(scope="module")
def groups(admin) -> dict[str, str]:  # noqa: F811
    out = {}
    for label in ("platform", "data"):
        r = admin.post("/groups", json={"name": f"web-{label}-{uuid.uuid4().hex[:6]}"})
        r.raise_for_status()
        out[label] = r.headers["Location"].rsplit("/", 1)[1]
    return out


def fresh_admin(stack) -> httpx.Client:
    """Admin REST client with a new token (master-realm tokens live 60 s; long tests outlive the module's)."""
    tok = httpx.post(
        f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": stack.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
            "password": stack["KC_BOOTSTRAP_ADMIN_PASSWORD"],
        },
    )
    tok.raise_for_status()
    return httpx.Client(
        base_url=f"{KEYCLOAK_ADMIN}/admin/realms/keyconnect",
        headers={"Authorization": f"Bearer {tok.json()['access_token']}"},
        timeout=15,
    )


@pytest.fixture(scope="module")
def make_user(stack):
    def make(*group_ids: str, is_admin: bool = False) -> dict:
        kc_admin = fresh_admin(stack)
        name, password = f"web-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
        r = kc_admin.post(
            "/users",
            json={
                "username": name,
                "enabled": True,
                "email": f"{name}@test.invalid",
                "emailVerified": True,
                "firstName": "Web",
                "lastName": "Test",
                "credentials": [{"type": "password", "value": password, "temporary": False}],
            },
        )
        r.raise_for_status()
        uid = r.headers["Location"].rsplit("/", 1)[1]
        for g in group_ids:
            kc_admin.put(f"/users/{uid}/groups/{g}").raise_for_status()
        if is_admin:
            role = kc_admin.get("/roles/keyconnect-admin").json()
            kc_admin.post(f"/users/{uid}/role-mappings/realm", json=[role]).raise_for_status()
        return {"id": uid, "username": name, "password": password}

    return make


def reset_signin_limit() -> None:
    """Sign-ins share one client IP here; the 10-per-minute limit is web-security's test (E3002), not ours."""
    r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)
    for key in r.scan_iter("kc:api:rate:signin:*"):
        r.delete(key)


def signed_in(user: dict) -> Browser:
    reset_signin_limit()
    b = Browser()
    b.sign_in(user["username"], user["password"])
    return b


def test_e405_api_path_redirects_but_me_answers_json_with_a_session(groups, make_user):
    """11.6 (E405): `/api` and `/api?x=1` 301 to `/api-access`; `/api/web/me` with a session is 200 JSON."""
    b = signed_in(make_user(groups["platform"]))
    for path in ("/api", "/api?x=1"):
        r = b.get(path)
        assert r.status_code == 301 and r.headers["location"] == "/api-access", path
    me = b.get("/api/web/me")
    assert me.status_code == 200 and me.headers["content-type"].startswith("application/json")
    # the new membership reaches keyconnect-api through the Keycloak event SPI (asynchronous)
    assert wait_until(lambda: b.get("/api/web/me").json()["group_state"] == "one", timeout=15)


def test_e408_revoking_another_users_device_is_refused(admin, groups, make_user):  # noqa: F811
    """11.9 (E408): Ana cannot revoke Ben's desktop session; Ben's offline session and app calls survive."""
    ben = make_user(groups["platform"])
    token = desktop_token(ben)
    app = {"Authorization": f"Bearer {token}", "X-KeyConnect-App": "1.0.0"}
    reg = httpx.put(f"{PROXY}/api/app/device", headers=app, json={"label": "ben-laptop", "app_version": "1.0.0"})
    assert reg.status_code == 200, reg.text
    ben_device = reg.json()["device_id"]
    ana = signed_in(make_user(groups["platform"]))
    r = ana.request("DELETE", f"/api/web/devices/{ben_device}", headers={"X-CSRF-Token": ana.csrf()})
    assert r.status_code in (403, 404), r.text
    assert admin.get(f"/users/{ben['id']}/offline-sessions/{_client_uuid(admin, 'kc-desktop')}").json()
    assert httpx.get(f"{PROXY}/api/app/accounts", headers=app).status_code == 200


def _client_uuid(admin, client_id: str) -> str:  # noqa: F811
    return admin.get("/clients", params={"clientId": client_id}).json()[0]["id"]


def test_e413_full_key_only_in_the_creation_response(groups, make_user):
    """11.13 (E413): the creation answer holds the full `sk-` key; the list never does."""
    b = signed_in(make_user(groups["platform"]))
    created = b.post("/api/web/keys", json={"name": "ci"}, headers={"X-CSRF-Token": b.csrf()})
    assert created.status_code == 201, created.text
    secret = created.json()["secret"]
    assert secret.startswith("sk-")
    for _ in range(2):  # list, and the list again as a reload fetches it
        listed = b.get("/api/web/keys")
        assert listed.status_code == 200
        assert secret not in listed.text
        (key,) = [k for k in listed.json() if k["name"] == "ci"]
        assert secret.startswith(key["prefix"].rstrip(".…")) and len(key["prefix"]) < len(secret)


def test_e420_server_address_ignores_forwarded_host(groups, make_user, stack):
    """11.18 (E420): the Open in app href is built from `/api/web/access` `base_url`, which is server config:
    a forged `X-Forwarded-Host` never reaches it, and it carries no cookie, code or token."""
    b = signed_in(make_user(groups["platform"]))
    plain = b.get("/api/web/access").json()["base_url"]
    forged = b.get("/api/web/access", headers={"X-Forwarded-Host": "evil.example"}).json()["base_url"]
    assert forged == plain and "evil.example" not in forged
    assert plain.endswith("/v1") and plain.count("?") == 0
    origin = plain.removesuffix("/v1")
    assert urlsplit(origin).hostname == stack["KEYCONNECT_DOMAIN"] and not urlsplit(origin).path
    assert not [v for v in b.jar.values() if v in plain]


def _kpi(b: Browser, tab: str, **params) -> httpx.Response:
    return b.get(f"/api/web/kpi/{tab}", params={"range": "24h", **params})


def _psql(db: str, sql: str) -> None:
    cmd = [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", db, "-v", "ON_ERROR_STOP=1", "-c", sql]
    r = subprocess.run(cmd, check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_e423_overview_counts_request_events_not_litellm_spend(groups, make_user, clock):
    """11.21 (E423): 37 request_events in the last 24 h totalling $4.10 and 50 LiteLLM spend log rows
    totalling $9.00: Overview (24h, Me) shows 37 requests and $4.10 at list price."""
    user = make_user(groups["platform"])
    b = signed_in(user)
    tag = uuid.uuid4().hex[:8]
    # 36 x $0.11 + 1 x $0.14 = $4.10, spread over the last 23 h (real time; the test clock is at offset 0)
    _psql(
        "keyconnect",
        "INSERT INTO request_events (request_id, ts, user_id, group_id, source, model, dialect, status_class,"
        " origin, http_status, cost_list_usd, streamed, input_tokens, output_tokens, cache_read_tokens,"
        " cost_estimate, failover, sticky) SELECT"
        f" '{tag}-' || i, now() - (i * interval '37 minutes'), '{user['id']}', '{groups['platform']}', 'own',"
        " 'anthropic/claude-sonnet-4-5', 'anthropic', 'success', 'provider', 200,"
        " CASE WHEN i = 1 THEN 0.14 ELSE 0.11 END, false, 100, 50, 0, false, false, false"
        " FROM generate_series(1, 37) AS i",
    )
    _psql(
        "litellm",
        'INSERT INTO "LiteLLM_SpendLogs" (request_id, call_type, spend, "startTime", "endTime", "user")'
        f" SELECT '{tag}-ll-' || i, 'acompletion', 0.18, now() - interval '1 hour', now() - interval '1 hour',"
        f" '{user['id']}' FROM generate_series(1, 50) AS i",
    )
    r = _kpi(b, "overview", scope="me")
    assert r.status_code == 200, r.text
    assert r.json()["requests"] == 37
    assert round(r.json()["cost_usd"], 2) == 4.10


def test_e422_member_cannot_read_all_or_another_group(groups, make_user):
    """11.20 (E422): a "platform" member asking for scope all, or group + "data"'s id, gets 403 and no KPIs."""
    b = signed_in(make_user(groups["platform"]))
    for tab in KPI_TABS:
        for params in ({"scope": "all"}, {"scope": "group", "group_id": groups["data"]}):
            r = _kpi(b, tab, **params)
            assert r.status_code == 403, (tab, params, r.text)
            assert "meta" not in r.json() and "requests" not in r.json()
        assert _kpi(b, tab, scope="group").status_code == 200, tab


def test_e427_admin_without_a_group_and_admin_in_one_group(groups, make_user):
    """11.23 (E427): a no-group admin gets "no group" (no values) for me/group and data for all;
    an admin in "platform" gets data for all three scopes."""
    lone = signed_in(make_user(is_admin=True))
    for scope in ("me", "group"):
        r = _kpi(lone, "overview", scope=scope)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["meta"]["no_group"] is True
        assert body["requests"] == 0 and body["cost_usd"] == 0 and body["top_models"] == []
    every = _kpi(lone, "overview", scope="all")
    assert every.status_code == 200 and every.json()["meta"]["no_group"] is False
    grouped = signed_in(make_user(groups["platform"], is_admin=True))
    for scope in ("me", "group", "all"):
        r = _kpi(grouped, "overview", scope=scope)
        assert r.status_code == 200 and r.json()["meta"]["no_group"] is False, (scope, r.text)


def test_e4013_admin_in_two_groups(groups, make_user):
    """11.31 (E4013): an admin in two groups gets 403 "Your account needs exactly one group" on me and group,
    and every group's KPIs on all."""
    b = signed_in(make_user(groups["platform"], groups["data"], is_admin=True))
    for scope in ("me", "group"):
        r = _kpi(b, "overview", scope=scope)
        assert r.status_code == 403, r.text
        assert "Your account needs exactly one group" in r.json()["error"]["message"]
    assert _kpi(b, "overview", scope="all").status_code == 200
