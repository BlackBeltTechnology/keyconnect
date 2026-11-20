"""L2: the `keyconnect` realm export imported at Keycloak start (tasks 5.1, 5.16).

Reads the realm through the Keycloak admin API (bootstrap admin of `master`, test port only).
"""

import base64
import hashlib
import html
import json
import re
import secrets
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from kcstack import KEYCLOAK_ADMIN, PROXY

REALM = "keyconnect"
CLIENTS = ("kc-web", "kc-desktop", "kc-gate", "litellm-admin", "kc-sync")


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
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
        base_url=f"{KEYCLOAK_ADMIN}/admin/realms/{REALM}",
        headers={"Authorization": f"Bearer {tok.json()['access_token']}"},
        timeout=15,
    )


def _client(kc: httpx.Client, client_id: str) -> dict:
    found = kc.get("/clients", params={"clientId": client_id}).json()
    assert len(found) == 1, client_id
    return found[0]


def test_realm_session_values(kc):
    realm = kc.get("").json()
    assert realm["accessTokenLifespan"] == 300
    assert realm["ssoSessionIdleTimeout"] == 8 * 3600
    assert realm["ssoSessionMaxLifespan"] == 30 * 86400
    assert realm["ssoSessionIdleTimeoutRememberMe"] == 30 * 86400
    assert realm["ssoSessionMaxLifespanRememberMe"] == 30 * 86400
    assert realm["revokeRefreshToken"] is True
    assert realm["rememberMe"] is True


def test_realm_password_policy_is_enforced(kc):
    """Security review 14.2 M6: the imported realm refuses short passwords and the username as password."""
    realm = kc.get("").json()
    assert {"length(8)", "notUsername", "notEmail", "passwordHistory(3)"} <= {
        p.strip() for p in realm.get("passwordPolicy", "").split(" and ")
    }
    assert realm["bruteForceProtected"] is True and realm["failureFactor"] <= 10
    name = f"realm-pw-{uuid.uuid4().hex[:6]}"
    for weak in ("short-1", name):  # 7 chars: under length(8)
        r = kc.post(
            "/users",
            json={
                "username": name,
                "enabled": True,
                "credentials": [{"type": "password", "value": weak, "temporary": False}],
            },
        )
        assert r.status_code == 400, (weak, r.status_code, r.text)


def test_admin_role_is_realm_management_composite(kc):
    """Fresh realm holds the composite role (identity)."""
    composites = kc.get("/roles/keyconnect-admin/composites").json()
    names = {r["name"] for r in composites if r.get("clientRole")}
    assert {"manage-users", "view-users", "query-groups"} <= names
    assert not names & {"manage-realm", "realm-admin", "manage-clients"}


def test_clients_exist_without_password_grant(kc):
    for cid in CLIENTS:
        c = _client(kc, cid)
        assert c["directAccessGrantsEnabled"] is False, cid
        assert c.get("implicitFlowEnabled") is False, cid
    assert _client(kc, "kc-desktop")["publicClient"] is True
    assert _client(kc, "kc-web")["attributes"].get("pkce.code.challenge.method") == "S256"
    assert _client(kc, "kc-sync")["serviceAccountsEnabled"] is True


def test_sync_service_account_reads_only(kc):
    sa = kc.get(f"/clients/{_client(kc, 'kc-sync')['id']}/service-account-user").json()
    rm = _client(kc, "realm-management")["id"]
    roles = {r["name"] for r in kc.get(f"/users/{sa['id']}/role-mappings/clients/{rm}").json()}
    assert {"view-users", "query-groups"} <= roles
    assert not any(r.startswith("manage-") for r in roles)


@pytest.mark.parametrize("client_id", CLIENTS[:4])
def test_password_grant_refused(stack, kc, client_id):
    """5.16 (E301): no client issues tokens for username/password."""
    secrets = {
        "kc-web": stack.get("KEYCLOAK_WEB_CLIENT_SECRET", ""),
        "kc-gate": stack.get("KEYCLOAK_GATE_CLIENT_SECRET", ""),
        "litellm-admin": stack.get("KEYCLOAK_LITELLM_CLIENT_SECRET", ""),
    }
    user = "realm-test-ana"
    if not kc.get("/users", params={"username": user, "exact": "true"}).json():
        kc.post(
            "/users",
            json={
                "username": user,
                "enabled": True,
                "email": "ana@realm-test.invalid",
                "firstName": "Ana",
                "lastName": "Test",
                "credentials": [{"type": "password", "value": "pw-Realm-1-long", "temporary": False}],
            },
        ).raise_for_status()
    data = {"grant_type": "password", "client_id": client_id, "username": user, "password": "pw-Realm-1-long"}
    if client_id in secrets:
        data["client_secret"] = secrets[client_id]
    r = httpx.post(f"{KEYCLOAK_ADMIN}/realms/{REALM}/protocol/openid-connect/token", data=data)
    assert r.status_code in (400, 401), r.text
    assert r.json()["error"] == "unauthorized_client"
    assert "access_token" not in r.json()


def _desktop_access_token(kc: httpx.Client) -> dict:
    """Authorization code + PKCE as the desktop app does it, the browser part scripted; returns the claims."""
    name, password = f"realm-desk-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
    kc.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@test.invalid",
            "emailVerified": True,
            "firstName": "Ana",
            "lastName": "Test",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    ).raise_for_status()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    redirect = "http://127.0.0.1:5123/callback"
    base = f"{PROXY}/auth/realms/{REALM}/protocol/openid-connect"
    query = {
        "client_id": "kc-desktop",
        "response_type": "code",
        "scope": "openid",
        "redirect_uri": redirect,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "s",
    }
    with httpx.Client(timeout=30, follow_redirects=True) as b:
        page = b.get(f"{base}/auth", params=query)
        page.raise_for_status()
        m = re.search(r'action="([^"]*login-actions/authenticate[^"]*)"', page.text)
        assert m, page.text[:500]
        cookie = "; ".join(f"{c.name}={c.value}" for c in b.cookies.jar)  # Secure cookies over http in tests
        done = b.post(
            html.unescape(m.group(1)),
            data={"username": name, "password": password, "credentialId": ""},
            headers={"Cookie": cookie},
            follow_redirects=False,
        )
        assert done.status_code == 302, done.text[-500:]
        code = parse_qs(urlsplit(done.headers["Location"]).query)["code"][0]
        tok = b.post(
            f"{base}/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "kc-desktop",
                "code": code,
                "redirect_uri": redirect,
                "code_verifier": verifier,
            },
        )
        tok.raise_for_status()
    payload = tok.json()["access_token"].split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def test_desktop_access_token_carries_sub(kc):
    """User clients have default client scopes: a kc-desktop access token names its user (`sub`)."""
    for cid in ("kc-web", "kc-desktop", "kc-gate"):
        assert {"basic", "profile", "email", "roles"} <= set(_client(kc, cid)["defaultClientScopes"]), cid
    claims = _desktop_access_token(kc)
    assert claims.get("sub") and claims["azp"] == "kc-desktop"
    assert claims.get("email", "").endswith("@test.invalid")
