"""WP-desktop L2: the app's sign-in, refresh and sign-out flows against the stack's Keycloak
(tasks 10.30, 12.9, 12.56, 12.62, 12.66, 12.67, 12.75).

The app runs as `l2_driver` (its Rust `session`/`tokens` code without the window). Its server is a capturing
proxy in front of the stack (`desktop_kit.CaptureProxy`), so the test sees every request the app makes and can
take the server offline. The browser part is scripted against the Keycloak login page.
"""

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from desktop_kit import (
    DESKTOP_CLIENT,
    REALM,
    CaptureProxy,
    Driver,
    Keycloak,
    browser_login,
    build_driver,
    sign_in,
)
from kcstack import PROXY, wait_until
from test_websec_bff import Browser  # WP-websec's scripted browser for the BFF sign-in


@pytest.fixture(scope="module")
def keycloak(stack) -> Keycloak:
    build_driver()
    return Keycloak(stack)


@pytest.fixture
def app():
    d = Driver()
    yield d
    d.close()


@pytest.fixture
def server():
    s = CaptureProxy()
    yield s
    s.down()


@pytest.mark.parametrize(
    ("redirect", "accepted"),
    [
        ("http://evil.example:5123/callback", False),
        ("http://127.0.0.1:5123/callback", True),
        ("http://[::1]:5123/callback", True),
        ("http://localhost:5123/callback", True),
    ],
)
def test_desktop_redirect_uris(keycloak, redirect, accepted):
    """10.30 (E387): Keycloak refuses a foreign redirect for the public desktop client, accepts loopback hosts."""
    q = urlencode(
        {
            "client_id": DESKTOP_CLIENT,
            "response_type": "code",
            "scope": "openid offline_access",
            "redirect_uri": redirect,
            "state": "s",
            "code_challenge": "x" * 43,
            "code_challenge_method": "S256",
        }
    )
    r = httpx.get(f"{PROXY}/auth/realms/{REALM}/protocol/openid-connect/auth?{q}", timeout=15)
    if accepted:
        assert r.status_code == 200 and "kc-form-login" in r.text
    else:
        assert r.status_code == 400 and "redirect_uri" in r.text.lower()


def test_pkce_sign_in_with_offline_access(keycloak, app, server):
    """12.9 (E444): S256 + offline_access on authorize; verifier and no secret on the token request; Keycloak
    holds an offline session for the desktop client."""
    user = keycloak.user()
    res = sign_in(app, server, user)
    assert res["answer"] == {"ok": True}
    assert res["loopback"].status_code == 200
    q = {k: v[0] for k, v in parse_qs(urlsplit(res["authorize"]).query).items()}
    assert q["code_challenge_method"] == "S256"
    assert "offline_access" in q["scope"].split()
    assert q["client_id"] == DESKTOP_CLIENT
    (token,) = server.tokens_sent()
    assert token["grant_type"] == "authorization_code" and token["code_verifier"]
    assert "client_secret" not in token
    reqs = [r for r in server.requests if r["path"].endswith("/openid-connect/token")]
    assert "Authorization" not in reqs[0]["headers"]
    assert len(keycloak.offline_sessions(user[0])) == 1


def test_cancel_then_late_redirect_gets_404(keycloak, app, server):
    """12.56 (F411): Cancel on "Finish in your browser", then the browser completes the earlier Keycloak redirect:
    the listener answers 404, no token is requested or stored. (Wizard steps: client/e2e/view.spec.ts.)"""
    user = keycloak.user()
    app.start("sign_in", server=server.origin, issuer=server.issuer, client_id=DESKTOP_CLIENT, label="x")
    url = app.event()["url"]
    assert app.send("cancel") == {"ok": True}
    assert browser_login(url, user[1], user[2]).status_code == 404
    assert server.tokens_sent() == []
    assert app.send("stored") == {"refresh": False}
    assert keycloak.offline_sessions(user[0]) == []


def test_app_sign_out_keeps_the_web_session(keycloak, app, server):
    """12.62 (F417): app and browser signed in; Sign out in the app ends the device's offline session and its
    stored token; the browser's web session still answers `/api/web/me`."""
    user = keycloak.user()
    web = Browser()
    web.sign_in(user[1], user[2])
    assert web.get("/api/web/me").status_code == 200
    assert sign_in(app, server, user)["answer"] == {"ok": True}
    assert len(keycloak.offline_sessions(user[0])) == 1
    assert app.send("sign_out") == {"ok": True, "retrying": False}
    assert keycloak.offline_sessions(user[0]) == []
    assert app.send("stored") == {"refresh": False}
    assert web.get("/api/web/me").status_code == 200


def test_replayed_refresh_token_signs_out(keycloak, app, server):
    """12.67 (X407): an old rotated refresh token replayed to Keycloak ends the session; the app's next
    refresh is refused and it shows the sign-in step with nothing stored."""
    server.short_tokens = True
    user = keycloak.user()
    assert sign_in(app, server, user)["answer"] == {"ok": True}
    assert app.send("access") == {"ok": True}  # refresh rotates the token
    first = server.tokens_sent()
    assert first[0]["grant_type"] == "authorization_code" and first[-1]["grant_type"] == "refresh_token"
    old = first[1]["refresh_token"]
    replay = httpx.post(
        f"{PROXY}/auth/realms/{REALM}/protocol/openid-connect/token",
        data={"grant_type": "refresh_token", "refresh_token": old, "client_id": DESKTOP_CLIENT},
        timeout=15,
    )
    assert replay.status_code == 400
    assert app.send("access") == {"error": "signed_out"}
    assert app.send("stored") == {"refresh": False}
    assert keycloak.offline_sessions(user[0]) == []


def test_sign_out_while_offline(keycloak, app, server):
    """12.75 (X447): sign out with the server unreachable: done at once, nothing stored; the revoke follows when
    the server is back and Keycloak then holds no offline session for the device."""
    user = keycloak.user()
    assert sign_in(app, server, user)["answer"] == {"ok": True}
    server.down()
    t0 = time.monotonic()
    assert app.send("sign_out", retry_ms=300) == {"ok": True, "retrying": True}
    assert time.monotonic() - t0 < 6
    assert app.send("stored") == {"refresh": False}
    assert len(keycloak.offline_sessions(user[0])) == 1
    server.up()
    assert app.event(timeout=15) == {"event": "revoked"}
    assert wait_until(lambda: keycloak.offline_sessions(user[0]) == [], timeout=10)


class _Config(BaseHTTPRequestHandler):
    status = 500
    body = b""

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)


@pytest.mark.parametrize(
    ("case", "why"), [("500", "error(500)"), ("invalid json", "notkeyconnect"), ("refused", "noanswer")]
)
def test_unusable_config_starts_no_sign_in(keycloak, app, case, why):
    """12.66 (X406): `/api/public/config` 500, invalid JSON or refused: the server could not be used, and why."""
    if case == "refused":
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            origin = f"http://127.0.0.1:{s.getsockname()[1]}"
        assert app.send("discover", server=origin) == {"error": f"unusable({why})"}
        return
    handler = type("H", (_Config,), {"status": 500 if case == "500" else 200, "body": b"{not json"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert app.send("discover", server=f"http://127.0.0.1:{srv.server_address[1]}") == {"error": f"unusable({why})"}
    finally:
        srv.shutdown()
