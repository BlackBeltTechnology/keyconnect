"""WP-theme L2 (run by WP-web): "Keep me signed in" is Keycloak remember-me; it never stretches the KeyConnect
web session (idle 8 h on the test clock). Sign-in goes through `/api/web/auth/login` and the themed login form.
"""

import html
import re
import uuid
from urllib.parse import urlencode

import pytest
from kcstack import PROXY
from test_web_session import reset_signin_limit
from test_websec_bff import Browser, admin, group  # noqa: F401  (fixtures)

IDLE = 8 * 3600


@pytest.fixture
def ana(admin, group) -> dict:  # noqa: F811
    name, password = f"rm-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
    r = admin.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@test.invalid",
            "emailVerified": True,
            "firstName": "Ana",
            "lastName": "Remember",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    admin.put(f"/users/{uid}/groups/{group[0]}").raise_for_status()
    return {"username": name, "password": password}


def remember_me_sign_in(b: Browser, user: dict) -> None:
    """`/api/web/auth/login` -> themed form with "Keep me signed in" checked -> callback."""
    reset_signin_limit()
    start = b.get(f"/api/web/auth/login?{urlencode({'return_to': '/metrics'})}")
    page = b.get(start.headers["location"])
    assert page.status_code == 200 and 'name="rememberMe"' in page.text, page.text[:300]
    action = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text).group(1)
    done = b.post(
        html.unescape(action),
        data={"username": user["username"], "password": user["password"], "rememberMe": "on", "credentialId": ""},
    )
    assert done.status_code == 302 and done.headers["location"].startswith(f"{PROXY}/api/web/auth/callback?")
    assert "KEYCLOAK_REMEMBER_ME" in b.jar
    assert b.get(done.headers["location"]).status_code == 302
    assert b.get("/api/web/me").status_code == 200


def silent_reauth(b: Browser) -> None:
    """A new BFF login rides the remembered Keycloak SSO session: no form, straight back to the callback."""
    start = b.get("/api/web/auth/login")
    assert start.status_code == 302
    kc = b.get(start.headers["location"])
    assert kc.status_code == 302, "Keycloak asked for the password again"
    assert kc.headers["location"].startswith(f"{PROXY}/api/web/auth/callback?")
    assert b.get(kc.headers["location"]).status_code == 302
    assert b.get("/api/web/me").status_code == 200


def test_e381_remember_me_keeps_the_keycloak_idle_timeout(ana, clock):
    """10.24 (E381): with remember-me and a live Keycloak SSO session, idle 8 h 1 m still ends the
    KeyConnect session: GET /api/web/accounts is 401."""
    b = Browser()
    remember_me_sign_in(b, ana)
    clock.advance(IDLE + 60)
    assert b.get("/api/web/accounts").status_code == 401


def test_e433_page_loads_at_7h59_and_reauth_without_password_at_8h01(ana, clock):
    """11.27 (E433): last use at T; at T+7h59m the next request is served; a fresh session idle until
    T+8h01m is refused and the redirect through Keycloak completes without a password prompt."""
    b = Browser()
    remember_me_sign_in(b, ana)
    clock.advance(IDLE - 60)
    assert b.get("/api/web/me").status_code == 200
    assert b.get("/metrics").status_code == 200  # the page itself, no redirect

    fresh = Browser()
    remember_me_sign_in(fresh, ana)
    clock.advance(IDLE + 60)
    assert fresh.get("/api/web/me").status_code == 401
    silent_reauth(fresh)
