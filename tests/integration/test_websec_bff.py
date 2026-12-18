"""L2 web-security against the stack: real Keycloak sign-in through Caddy, BFF session, CSRF, refresh,
logout, Keycloak back-channel logout, desktop bearer + 426, public config, headers, history paths.

Cookies are handled by hand (`Browser`): the `__Host-` cookies are Secure, which browsers send to
http://localhost but httpx does not.
"""

import base64
import hashlib
import html
import re
import secrets
import time
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import kcmembership as members
import pytest
import redis
from kcstack import PROXY, REDIS_KC_PORT, wait_until

REALM = "keyconnect"
ISSUER = f"{PROXY}/auth/realms/{REALM}"
SESSION, LOGIN = "__Host-kc-session", "__Host-kc-login"


def reset_signin_limit() -> None:
    r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)
    for key in r.scan_iter("kc:api:rate:signin:*"):
        r.delete(key)


class Browser:
    """Follows nothing by itself; keeps every cookie by name (one host) and sends them all."""

    def __init__(self):
        self.http = httpx.Client(timeout=30, follow_redirects=False)
        self.jar: dict[str, str] = {}
        self.last_set: dict[str, str] = {}  # raw Set-Cookie per name from the last response

    def request(self, method: str, url: str, **kw) -> httpx.Response:
        if url.startswith("/"):
            url = PROXY + url
        headers = {**kw.pop("headers", {})}
        if self.jar:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar.items())
        r = self.http.request(method, url, headers=headers, **kw)
        self.last_set = {}
        for raw in r.headers.get_list("set-cookie"):
            name, _, rest = raw.partition("=")
            value = rest.split(";", 1)[0]
            self.last_set[name] = raw
            if re.search(r"(?i)max-age=0\b", raw) or re.search(r"(?i)expires=thu, 01 jan 1970", raw):
                self.jar.pop(name, None)
            else:
                self.jar[name] = value
        return r

    def get(self, url: str, **kw) -> httpx.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw) -> httpx.Response:
        return self.request("POST", url, **kw)

    def keycloak_login(self, page: httpx.Response, username: str, password: str) -> httpx.Response:
        m = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text) or re.search(
            r'action="([^"]*login-actions/authenticate[^"]*)"', page.text
        )
        assert m, page.text[:500]
        r = self.post(html.unescape(m.group(1)), data={"username": username, "password": password, "credentialId": ""})
        assert r.status_code == 302, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))[-600:]
        return r

    def sign_in(self, username: str, password: str, return_to: str = "/metrics") -> httpx.Response:
        reset_signin_limit()  # every test signs in from the same IP; the limit itself is E3002's test
        start = self.get(f"/api/web/auth/login?{urlencode({'return_to': return_to})}")
        assert start.status_code == 302, start.text
        page = self.get(start.headers["location"])
        if page.status_code == 200:  # login form (no Keycloak SSO session yet)
            page = self.keycloak_login(page, username, password)
        assert page.headers["location"].startswith(f"{PROXY}/api/web/auth/callback?"), page.headers["location"]
        done = self.get(page.headers["location"])
        assert done.status_code == 302, done.text
        return done

    def callback(self, url: str) -> httpx.Response:
        """A browser navigation to the callback. After a fresh sign-in the BFF has Keycloak offer a passkey (AIA
        `webauthn-register-passwordless`): "Not now" (`cancel-aia`), back on the callback with a new code."""
        done = self.get(url, headers={"Sec-Fetch-Mode": "navigate"})
        if done.status_code == 302 and "kc_action=" in done.headers["location"]:
            page = self.get(done.headers["location"])
            if page.status_code == 302:  # Keycloak's own hop to its required-action page
                page = self.get(page.headers["location"])
            m = re.search(r'id="kc-webauthn-settings-form" action="([^"]+)"', page.text)
            assert m, page.text[:500]
            back = self.post(html.unescape(m.group(1)), data={"cancel-aia": "true"})
            assert back.status_code == 302 and "kc_action_status=cancelled" in back.headers["location"], back.text[:300]
            done = self.get(back.headers["location"], headers={"Sec-Fetch-Mode": "navigate"})
        return done

    def csrf(self) -> str:
        return self.get("/api/web/me").json()["csrf_token"]


@pytest.fixture(scope="module")
def admin(stack) -> httpx.Client:
    """Keycloak admin REST for the realm; re-fetches the 60 s master token on a 401 (`test_sync_events`)."""
    from test_sync_events import admin_client

    return admin_client(stack)


@pytest.fixture(scope="module")
def group(admin) -> tuple[str, str]:
    name = f"ws-{uuid.uuid4().hex[:6]}"
    return members.group(name), name  # a KeyConnect group


@pytest.fixture
def user(admin, group) -> dict:
    name, password = f"ws-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
    r = admin.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@test.invalid",
            "emailVerified": True,
            "firstName": "Ana",
            "lastName": "Websec",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    members.join(uid, group[0])
    return {"id": uid, "username": name, "password": password, "group": group}


def test_issuer_matches_keycloak_and_public_config(stack):
    """E369 (10.12) via Caddy: public config names the issuer Keycloak itself reports; nothing secret."""
    cfg = httpx.get(f"{PROXY}/api/public/config").json()
    disco = httpx.get(f"{ISSUER}/.well-known/openid-configuration").json()
    assert cfg["issuer"] == disco["issuer"] == ISSUER
    assert cfg["desktop_client_id"] == "kc-desktop" and cfg["api_version"] and cfg["features"]
    assert not [k for k in cfg if "secret" in k.lower()]
    health = httpx.get(f"{PROXY}/healthz")
    assert health.status_code == 200 and health.json() == {"status": "ok"}


def test_sign_in_sets_only_the_session_cookie(user):
    b = Browser()
    start = b.get("/api/web/auth/login?return_to=/metrics/cost")
    raw = b.last_set[LOGIN]
    assert re.search(r"(?i)samesite=lax", raw) and re.search(r"(?i)max-age=600", raw) and "Secure" in raw
    page = b.keycloak_login(b.get(start.headers["location"]), user["username"], user["password"])
    done = b.get(page.headers["location"])
    assert done.status_code == 302 and done.headers["location"] == "/metrics/cost"
    raw = b.last_set[SESSION]
    assert re.search(r"(?i)samesite=strict", raw) and "HttpOnly" in raw and "Secure" in raw and "Path=/" in raw
    assert LOGIN not in b.jar
    assert "eyJ" not in str(done.headers) + done.text  # no token reaches the browser
    me = b.get("/api/web/me")
    assert me.status_code == 200, me.text
    body = me.json()
    assert body["user_id"] == user["id"] and body["group"]["name"] == user["group"][1] and body["csrf_token"]


def test_callback_without_login_cookie(user):
    """E363 (10.6): valid session, no `__Host-kc-login`: 401 and no new session cookie."""
    b = Browser()
    b.sign_in(user["username"], user["password"])
    r = b.get("/api/web/auth/callback?code=x&state=y")
    assert r.status_code == 401 and SESSION not in b.last_set


@pytest.mark.parametrize("first", ["B", "A"])
def test_two_tabs_sign_in_at_once(user, first):
    """E3020 (10.84): two tabs of one browser start sign-in (one `__Host-kc-login`, one Keycloak auth session);
    one submits Keycloak's form, the other reloads it (what Keycloak's page does once the other tab signed in):
    both land signed in on their own `return_to`. A third tab's callback carried by another browser's login
    cookie creates no session, and that tab still finishes in its own browser."""
    reset_signin_limit()
    b = Browser()
    starts = {
        "A": b.get("/api/web/auth/login?return_to=/metrics/cost"),
        "B": b.get("/api/web/auth/login?return_to=/api-access"),
    }
    binding = b.jar[LOGIN]
    pages = {tab: b.get(start.headers["location"]) for tab, start in starts.items()}
    assert b.jar[LOGIN] == binding and all(p.status_code == 200 for p in pages.values())
    second = "A" if first == "B" else "B"
    landed = {}
    for tab in (first, second):
        if tab == first:
            kc = b.keycloak_login(pages[tab], user["username"], user["password"])
        else:  # Keycloak SSO session exists now: the reload goes straight back with a code
            kc = b.get(starts[tab].headers["location"])
            assert kc.status_code == 302, kc.text[:300]
        assert kc.headers["location"].startswith(f"{PROXY}/api/web/auth/callback?"), kc.headers["location"]
        done = b.callback(kc.headers["location"])
        assert done.status_code == 302 and SESSION in b.last_set, done.text
        landed[tab] = done.headers["location"]
        assert b.get("/api/web/me").status_code == 200
    assert landed == {"A": "/metrics/cost", "B": "/api-access"}
    assert LOGIN not in b.jar  # cleared with the last pending sign-in

    other = Browser()
    other.get("/api/web/auth/login")  # its own binding
    assert other.jar[LOGIN] != binding
    tab_c = b.get("/api/web/auth/login?return_to=/download")
    kc = b.get(tab_c.headers["location"])  # SSO: straight back with a code
    assert kc.status_code == 302 and "/api/web/auth/callback?" in kc.headers["location"]
    stolen = other.get(kc.headers["location"])
    assert stolen.status_code == 401 and SESSION not in other.last_set and SESSION not in other.jar
    own = b.get(kc.headers["location"])
    assert own.status_code == 302 and own.headers["location"] == "/download" and SESSION in b.last_set


def test_csrf_foreign_token(user, admin, group):
    """E364 (10.7): GET without CSRF 200; POST with another session's CSRF 403, no key created."""
    a, other = Browser(), Browser()
    a.sign_in(user["username"], user["password"])
    other.sign_in(user["username"], user["password"])
    foreign = other.csrf()
    assert a.get("/api/web/keys").status_code == 200
    before = a.get("/api/web/keys").json()
    r = a.post("/api/web/keys", json={"name": "csrf-test"}, headers={"X-CSRF-Token": foreign})
    assert r.status_code == 403
    assert a.get("/api/web/keys").json() == before


def test_refresh_after_access_token_expiry(user, clock):
    """Refresh with the real Keycloak: past the 5-minute access token the session keeps working."""
    b = Browser()
    b.sign_in(user["username"], user["password"])
    clock.advance(301)
    assert b.get("/api/web/me").status_code == 200
    clock.advance(301)
    assert b.get("/api/web/me").status_code == 200


def test_logout_ends_keycloak_session(user):
    b = Browser()
    b.sign_in(user["username"], user["password"])
    r = b.post("/api/web/auth/logout", headers={"X-CSRF-Token": b.csrf()})
    assert r.status_code == 200
    url = r.json()["end_session_url"]
    assert url.startswith(f"{ISSUER}/protocol/openid-connect/logout?") and "token" not in url
    assert SESSION not in b.jar and b.get("/api/web/me").status_code == 401
    end = b.get(url)
    assert end.status_code in (200, 302)
    start = b.get("/api/web/auth/login")
    page = b.get(start.headers["location"])
    assert page.status_code == 200 and "kc-form-login" in page.text  # Keycloak asks for the password again


def test_admin_logout_in_keycloak_ends_the_web_session(user, admin):
    """Back-channel logout: an admin ends the user's sessions in Keycloak; the next web request is 401."""
    b = Browser()
    b.sign_in(user["username"], user["password"])
    assert b.get("/api/web/me").status_code == 200
    admin.post(f"/users/{user['id']}/logout").raise_for_status()
    assert wait_until(lambda: b.get("/api/web/me").status_code == 401, timeout=15)


def test_forged_logout_token_is_rejected(user):
    """E372 (10.15) via Caddy: an unsigned token is rejected and the session still answers."""
    b = Browser()
    b.sign_in(user["username"], user["password"])
    claims = {
        "iss": ISSUER,
        "aud": "kc-web",
        "sub": user["id"],
        "events": {"http://schemas.openid.net/event/backchannel-logout": {}},
    }
    seg = [base64.urlsafe_b64encode(x).rstrip(b"=").decode() for x in (b'{"alg":"none"}', str(claims).encode())]
    r = httpx.post(f"{PROXY}/api/keycloak/backchannel-logout", data={"logout_token": f"{seg[0]}.{seg[1]}."})
    assert r.status_code == 400
    assert b.get("/api/web/me").status_code == 200


def desktop_token(user) -> str:
    return desktop_tokens(user)["access_token"]


def desktop_tokens(user) -> dict:
    """kc-desktop Authorization Code + PKCE with a loopback redirect (no listener needed: read the 302)."""
    b = Browser()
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
    page = b.get(f"{ISSUER}/protocol/openid-connect/auth?{urlencode(q)}")
    done = b.keycloak_login(page, user["username"], user["password"])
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
    access = tok.json()["access_token"]
    payload = access.split(".")[1]
    if '"sub"' not in base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode():
        pytest.skip("kc-desktop access tokens carry no `sub` until the realm gives kc-desktop the `basic` scope")
    return tok.json()


def _refresh(refresh_token: str) -> httpx.Response:
    return httpx.post(
        f"{ISSUER}/protocol/openid-connect/token",
        data={"grant_type": "refresh_token", "client_id": "kc-desktop", "refresh_token": refresh_token},
    )


def test_refresh_token_reuse_allowed_once_then_the_session_ends(user):
    """never-sign-users-out (user decision): rotation stays on with refreshTokenMaxReuse 1. A refresh answer lost on
    the way (network cut, sleep) or a failed keychain save leaves the app with the old token: one retry with it
    works. A further use of that old token (a copy someone else holds) is refused (`invalid_grant`)."""
    old = desktop_tokens(user)["refresh_token"]
    first = _refresh(old)
    assert first.status_code == 200, first.text  # the answer the app never received
    retry = _refresh(old)
    assert retry.status_code == 200, retry.text  # the app's retry with the token it still holds
    again = _refresh(old)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant", again.text


def test_desktop_bearer_and_app_version(user):
    """E389 (10.32) / E3018 (10.51) via Caddy, with a real kc-desktop token (minAppVersion default 0.0.0)."""
    token = desktop_token(user)
    h = {"Authorization": f"Bearer {token}"}
    ok = httpx.get(f"{PROXY}/api/app/me", headers={**h, "X-KeyConnect-App": "1.0.0"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["user_id"] == user["id"]
    for bad in (None, "abc"):
        hh = dict(h) if bad is None else {**h, "X-KeyConnect-App": bad}
        r = httpx.get(f"{PROXY}/api/app/me", headers=hh)
        assert r.status_code == 426 and r.json()["error"]["type"] == "keyconnect_app_update_required"
    assert httpx.get(f"{PROXY}/api/app/me", headers={"X-KeyConnect-App": "1.0.0"}).status_code == 401


def test_session_cookie_on_desktop_route(user):
    b = Browser()
    b.sign_in(user["username"], user["password"])
    assert b.get("/api/app/accounts", headers={"X-KeyConnect-App": "9.9.9"}).status_code == 401


@pytest.mark.parametrize("path,status", [("/metrics/cost", 200), ("/api/web/me", 401), ("/api/web/nope", 404)])
def test_headers_and_history_paths_through_caddy(stack, path, status):
    """E393 (10.36) and the history-path fallback (WP-web request) through Caddy."""
    r = httpx.get(f"{PROXY}{path}")
    assert r.status_code == status
    csp = r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp and "style-src 'self'" in csp and "unsafe-inline" not in csp
    assert "preload" not in r.headers["strict-transport-security"]
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer"


def test_signed_out_page_is_the_web_client(stack):
    """E362 (10.5): `/apiv2` and `/api-access` are web pages (never 401 JSON); `/api` 301 to `/api-access`."""
    for path in ("/apiv2", "/api-access"):
        r = httpx.get(f"{PROXY}{path}")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    r = httpx.get(f"{PROXY}/api", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/api-access"


def test_timeouts_are_kept_on_the_server(user, clock):
    """E381 (10.24): idle 8 h 1 m ends the KeyConnect session even with a live Keycloak SSO session."""
    b = Browser()
    b.sign_in(user["username"], user["password"])
    clock.advance(8 * 3600 + 60)
    assert b.get("/api/web/me").status_code == 401
    time.sleep(0)  # the Keycloak SSO session is untouched: signing in again needs no password
    start = b.get("/api/web/auth/login")
    assert b.get(start.headers["location"]).status_code == 302


def test_passkey_offer_after_a_fresh_browser_sign_in(user, admin):
    """Passkeys: a browser's fresh password sign-in goes back to Keycloak once for its passkey offer (no session yet);
    "Not now" returns to the callback (`kc_action_status=cancelled`) and signs in to `return_to`. The user keeps only
    a password. An SSO sign-in later than a minute after the password gets no offer."""
    reset_signin_limit()
    b = Browser()
    start = b.get("/api/web/auth/login?return_to=/api-access")
    kc = b.keycloak_login(b.get(start.headers["location"]), user["username"], user["password"])
    offer = b.get(kc.headers["location"], headers={"Sec-Fetch-Mode": "navigate"})
    assert offer.status_code == 302 and SESSION not in b.last_set
    assert "kc_action=webauthn-register-passwordless%3Askip_if_exists" in offer.headers["location"]
    page = b.get(offer.headers["location"])
    assert "/login-actions/required-action?execution=webauthn-register-passwordless" in page.headers["location"]
    page = b.get(page.headers["location"])
    assert page.status_code == 200
    assert "Add a passkey" in page.text and "Not now" in page.text
    m = re.search(r'id="kc-webauthn-settings-form" action="([^"]+)"', page.text)
    back = b.post(html.unescape(m.group(1)), data={"cancel-aia": "true"})
    assert "kc_action_status=cancelled" in back.headers["location"]
    done = b.get(back.headers["location"], headers={"Sec-Fetch-Mode": "navigate"})
    assert done.status_code == 302 and done.headers["location"] == "/api-access" and SESSION in b.last_set
    uid = admin.get("/users", params={"username": user["username"], "exact": "true"}).json()[0]["id"]
    assert [c["type"] for c in admin.get(f"/users/{uid}/credentials").json()] == ["password"]
