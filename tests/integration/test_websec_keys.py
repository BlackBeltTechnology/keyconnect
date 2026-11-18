"""L2 with real sessions: key-creation rate limit (default and operator-set, read from the running config),
authorization from the membership store for a desktop token, and no secret in any service log after a full
web sign-in, BFF refresh, desktop sign-in and key creation.

Tasks 10.43 (E3001), 10.46 (E3004), 10.35 (E392), 10.42 (E399).
"""

import base64
import hashlib
import secrets
import subprocess
import time
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
import redis
from kcstack import COMPOSE, KEYCLOAK_ADMIN, PROXY, REDIS_KC_PORT, ROOT, wait_until
from test_websec_bff import ISSUER, Browser, admin  # noqa: F401 (admin is a fixture)

COMPOSE_W = [*COMPOSE[:-2], "-f", str(ROOT / "tests/integration/websec_compose.yaml"), *COMPOSE[-2:]]
APP = {"X-KeyConnect-App": "1.0.0"}


def compose(*args: str, cmd: list[str] | None = None) -> str:
    out = subprocess.run([*(cmd or COMPOSE), *args], capture_output=True, text=True, check=True, cwd=ROOT)
    return out.stdout + out.stderr


def keys_per_hour() -> int:
    """The running keyconnect-api's configured limit (default 10 when unset)."""
    out = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "printenv", "KEYCONNECT_RATELIMIT_KEYS_PER_HOUR"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    return int(out.stdout.strip() or 10)


def reset_signin_limit() -> None:
    r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)
    for key in r.scan_iter("kc:api:rate:signin:*"):
        r.delete(key)


@pytest.fixture(scope="module")
def groups(admin) -> dict[str, str]:  # noqa: F811
    out = {}
    for label in ("platform", "data"):
        r = admin.post("/groups", json={"name": f"wsk-{label}-{uuid.uuid4().hex[:6]}"})
        r.raise_for_status()
        out[label] = r.headers["Location"].rsplit("/", 1)[1]
    return out


def fresh_admin(stack) -> httpx.Client:
    """Admin REST client with a new token (master-realm tokens live 60 s)."""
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


@pytest.fixture
def make_user(stack, groups):
    def make(group: str = "platform") -> dict:
        kc_admin = fresh_admin(stack)
        name, password = f"wsk-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
        r = kc_admin.post(
            "/users",
            json={
                "username": name,
                "enabled": True,
                "email": f"{name}@test.invalid",
                "emailVerified": True,
                "firstName": "Key",
                "lastName": "Test",
                "credentials": [{"type": "password", "value": password, "temporary": False}],
            },
        )
        r.raise_for_status()
        uid = r.headers["Location"].rsplit("/", 1)[1]
        kc_admin.put(f"/users/{uid}/groups/{groups[group]}").raise_for_status()
        return {"id": uid, "username": name, "password": password}

    return make


def signed_in(user: dict) -> tuple[Browser, str]:
    """Web sign-in; returns the browser and the authorization code Keycloak sent to the callback."""
    reset_signin_limit()
    b = Browser()
    start = b.get(f"/api/web/auth/login?{urlencode({'return_to': '/metrics'})}")
    page = b.get(start.headers["location"])
    if page.status_code == 200:
        page = b.keycloak_login(page, user["username"], user["password"])
    callback = page.headers["location"]
    assert b.get(callback).status_code == 302
    assert wait_until(lambda: b.get("/api/web/me").json().get("group_state") == "one", 30)  # membership synced
    return b, parse_qs(urlsplit(callback).query)["code"][0]


def desktop_tokens(b: Browser) -> dict:
    """kc-desktop Authorization Code + PKCE on the browser's Keycloak SSO session; the token answer + code."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    redirect = "http://127.0.0.1:53682/callback"
    q = {
        "response_type": "code",
        "client_id": "kc-desktop",
        "redirect_uri": redirect,
        "scope": "openid offline_access",
        "state": "s1",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    done = b.get(f"{ISSUER}/protocol/openid-connect/auth?{urlencode(q)}")
    assert done.status_code == 302, done.text[:300]
    code = parse_qs(urlsplit(done.headers["location"]).query)["code"][0]
    tok = httpx.post(
        f"{ISSUER}/protocol/openid-connect/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "kc-desktop",
            "code": code,
            "redirect_uri": redirect,
            "code_verifier": verifier,
        },
    )
    tok.raise_for_status()
    return {**tok.json(), "code": code}


def create_key(b: Browser, name: str) -> httpx.Response:
    return b.post("/api/web/keys", json={"name": name}, headers={"X-CSRF-Token": b.csrf()})


def own_keys(b: Browser) -> int:
    return len(b.get("/api/web/keys").json())


def assert_limit(b: Browser, limit: int) -> None:
    for i in range(limit):
        r = create_key(b, f"k{i}")
        assert r.status_code == 201, (i, r.text)
    over = create_key(b, "over")
    assert over.status_code == 429, over.text
    assert int(over.headers["Retry-After"]) > 0
    assert own_keys(b) == limit


def test_key_creation_limit_from_config(make_user, clock):
    """E3001: default limit read from the running config; N created, N+1 429, window passed -> 201."""
    limit = keys_per_hour()
    b, _ = signed_in(make_user())
    assert_limit(b, limit)
    clock.advance(3601)
    assert create_key(b, "next-hour").status_code == 201


@pytest.fixture
def three_per_hour(tmp_path):
    extra = tmp_path / "websec-keys-3.yaml"
    extra.write_text('services:\n  keyconnect-api:\n    environment: { KEYCONNECT_RATELIMIT_KEYS_PER_HOUR: "3" }\n')
    cmd = [*COMPOSE_W[:-2], "-f", str(extra), *COMPOSE_W[-2:]]
    try:
        compose("up", "-d", "--no-deps", "--no-build", "--wait", "keyconnect-api", cmd=cmd)
        yield
    finally:
        compose("up", "-d", "--no-deps", "--no-build", "--wait", "keyconnect-api", cmd=COMPOSE_W)


def test_operator_sets_key_creation_limit(make_user, three_per_hour):
    """E3004: the configured 3/hour (read back from the running container) -> 4th is 429, 3 keys exist."""
    limit = keys_per_hour()
    assert limit == 3
    b, _ = signed_in(make_user())
    assert_limit(b, limit)


def test_desktop_token_sees_only_its_group(make_user, groups):
    """E392: a platform member asking for group=data gets 403 or only platform records."""
    b, _ = signed_in(make_user("platform"))
    token = desktop_tokens(b)["access_token"]
    h = {"Authorization": f"Bearer {token}", **APP}
    r = httpx.get(f"{PROXY}/api/app/accounts", params={"group": groups["data"]}, headers=h)
    assert r.status_code in (200, 403), r.text
    assert groups["data"] not in r.text
    if r.status_code == 200:
        assert all(a.get("group_id") in (None, groups["platform"]) for a in r.json())


def test_no_secret_in_any_service_log(make_user, clock):
    """E399: web sign-in, BFF refresh, desktop sign-in, key creation -> none of their secrets in any log;
    Caddy's line for the callback carries no query string."""
    since = time.time() - 1
    b, web_code = signed_in(make_user())
    session, csrf = b.jar["__Host-kc-session"], b.csrf()
    clock.advance(301)  # BFF refresh with the real Keycloak
    assert b.get("/api/web/me").status_code == 200
    desk = desktop_tokens(b)
    bearer = {"Authorization": f"Bearer {desk['access_token']}", **APP}
    assert httpx.get(f"{PROXY}/api/app/me", headers=bearer).is_success
    secret = create_key(b, "logcheck").json()["secret"]
    time.sleep(2)
    logs = compose("logs", "--no-color", "--since", str(int(since)), cmd=COMPOSE_W)
    for name, value in {
        "web auth code": web_code,
        "desktop auth code": desk["code"],
        "desktop refresh token": desk["refresh_token"],
        "desktop access token": desk["access_token"],
        "session cookie": session,
        "csrf token": csrf,
        "api key": secret,
    }.items():
        assert value not in logs, name
    callback_lines = [line for line in logs.splitlines() if "/api/web/auth/callback" in line]
    assert callback_lines, "no callback line in the logs"
    for line in callback_lines:  # Caddy keeps the path, the query is replaced
        assert "code=" not in line and "state=" not in line, line
        assert "/api/web/auth/callback?" not in line.replace("/api/web/auth/callback?[redacted]", ""), line
