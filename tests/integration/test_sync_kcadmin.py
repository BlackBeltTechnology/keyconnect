"""L2: the `keyconnect-admin` composite manages the `keyconnect` realm's users only (litellm-admin, identity).
WP-sync, tasks 5.8, 5.34.

An admin passes the gate (`test_websec_gate`: password + TOTP enrolment) and then gets the admin console's
own token (`security-admin-console`, PKCE code flow on the Keycloak session the gate left), exactly what
`kcadmin.<domain>` hands the browser. Admin REST calls go through Caddy on `kcadmin.<domain>`.
"""

import base64
import hashlib
import secrets
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

from test_websec_gate import (
    KA,
    PORT,
    PROXY,
    REALM,
    HostBrowser,
    admin_api,  # noqa: F401  (fixture)
    enrol_totp,
    make_user,
    start_gate,
)

CONSOLE = f"http://{KA}:{PORT}/auth/admin/{REALM}/console/"


def console_token(admin_api) -> tuple[HostBrowser, str]:  # noqa: F811
    """Gate sign-in of a fresh `keyconnect-admin` user, then the console's code flow -> access token."""
    _uid, name, password = make_user(admin_api, admin=True)
    b = HostBrowser()
    done = enrol_totp(b, start_gate(b, name, password))
    assert b.go("GET", done.headers["location"]).status_code == 302
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = {
        "client_id": "security-admin-console",
        "redirect_uri": CONSOLE,
        "response_type": "code",
        "scope": "openid",
        "state": uuid.uuid4().hex,
        "nonce": uuid.uuid4().hex,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    r = b.go("GET", f"{PROXY}/auth/realms/{REALM}/protocol/openid-connect/auth?{urlencode(q)}")
    assert r.status_code == 302, r.text[:400]
    code = parse_qs(urlsplit(r.headers["location"]).query)["code"][0]
    tok = b.go(
        "POST",
        f"{PROXY}/auth/realms/{REALM}/protocol/openid-connect/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "security-admin-console",
            "code": code,
            "redirect_uri": CONSOLE,
            "code_verifier": verifier,
        },
    )
    assert tok.status_code == 200, tok.text
    return b, tok.json()["access_token"]


def test_admin_composite_cannot_touch_master_or_realm_settings(admin_api):  # noqa: F811
    """E319 (5.34) / E196 (5.8): via `kcadmin.<domain>` the composite lists `keyconnect` users (it works),
    but adding a user in `master`, reading `master` and PUT `keyconnect` realm settings are all 403."""
    b, token = console_token(admin_api)
    h = {"Authorization": f"Bearer {token}"}
    base = f"http://{KA}:{PORT}/auth/admin/realms"
    ok = b.go("GET", f"{base}/{REALM}/users", headers=h, params={"max": 1})
    assert ok.status_code == 200, ok.text
    user = {"username": f"evil-{uuid.uuid4().hex[:6]}", "enabled": True}
    assert b.go("POST", f"{base}/master/users", headers=h, json=user).status_code == 403
    assert b.go("GET", f"{base}/master/users", headers=h).status_code == 403
    realm = b.go("GET", f"{base}/{REALM}", headers=h)
    body = realm.json() if realm.status_code == 200 else {"realm": REALM}
    r = b.go("PUT", f"{base}/{REALM}", headers=h, json={**body, "displayName": "hijacked"})
    assert r.status_code == 403, r.text
    assert admin_api.get("").json().get("displayName") != "hijacked"
