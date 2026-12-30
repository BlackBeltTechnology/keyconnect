"""L2: the `keyconnect` realm export imported at Keycloak start (tasks 5.1, 5.16) and applied to a running realm by
realm-sync (keycloak-config-cli); passkeys as the main sign-in.

Reads the realm through the Keycloak admin API (bootstrap admin of `master`, test port only).
"""

import base64
import hashlib
import html
import json
import re
import secrets
import subprocess
import uuid
from urllib.parse import parse_qs, quote, urlsplit

import httpx
import pytest
from kcstack import COMPOSE, KEYCLOAK_ADMIN, PROXY, ROOT
from test_websec_bff import Browser

REALM = "keyconnect"
CLIENTS = ("kc-web", "kc-desktop", "kc-gate", "litellm-admin", "kc-sessions")


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return _admin(stack)


def _admin(stack) -> httpx.Client:
    """Admin API client (master admin token, valid 60 s)."""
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
    assert realm["offlineSessionIdleTimeout"] == 90 * 86400  # never-sign-users-out D5
    assert realm["offlineSessionMaxLifespanEnabled"] is False


def test_realm_password_policy_is_enforced(kc):
    """Security review 14.2 M6: the imported realm refuses short passwords and the username as password."""
    realm = kc.get("").json()
    assert {"length(8)", "notUsername", "notEmail", "passwordHistory(3)"} <= {
        p.strip() for p in realm.get("passwordPolicy", "").split(" and ")
    }
    assert realm["bruteForceProtected"] is True and realm["failureFactor"] <= 10
    name = f"realm-pw-{uuid.uuid4().hex[:6]}@realm-test.invalid"
    for weak in ("short-1", name):  # under 8 characters; the email, which is the username
        r = kc.post(
            "/users",
            json={
                "email": name,
                "enabled": True,
                "credentials": [{"type": "password", "value": weak, "temporary": False}],
            },
        )
        assert r.status_code == 400 and "assword" in r.text, (weak, r.status_code, r.text)


def test_keycloak_holds_no_keyconnect_roles_and_sign_up_is_on(kc):
    """keyconnect-owns-membership 3.3: no `keyconnect-admin`/`keyconnect-group-admin` role, no `kc-sync`, sign-up
    without any mail (group-admins-and-admin-plugin D5); `kc-sessions` holds manage-users, view-users and
    view-events only."""
    assert kc.get("/roles/keyconnect-admin").status_code == 404
    assert kc.get("/roles/keyconnect-group-admin").status_code == 404
    assert kc.get("/clients", params={"clientId": "kc-sync"}).json() == []
    realm = kc.get("").json()
    assert realm["registrationAllowed"] is True and realm["verifyEmail"] is False
    assert realm["resetPasswordAllowed"] is False
    assert "keyconnect-events" not in realm.get("eventsListeners", [])
    sa = kc.get(f"/clients/{_client(kc, 'kc-sessions')['id']}/service-account-user").json()
    rm = _client(kc, "realm-management")["id"]
    roles = {r["name"] for r in kc.get(f"/users/{sa['id']}/role-mappings/clients/{rm}").json()}
    assert roles == {"manage-users", "view-users", "view-events"}


def test_clients_exist_without_password_grant(kc):
    for cid in CLIENTS:
        c = _client(kc, cid)
        assert c["directAccessGrantsEnabled"] is False, cid
        assert c.get("implicitFlowEnabled") is False, cid
    assert _client(kc, "kc-desktop")["publicClient"] is True
    assert _client(kc, "kc-web")["attributes"].get("pkce.code.challenge.method") == "S256"


@pytest.mark.parametrize("client_id", CLIENTS[:4])
def test_password_grant_refused(stack, kc, client_id):
    """5.16 (E301): no client issues tokens for username/password."""
    secrets = {
        "kc-web": stack.get("KEYCLOAK_WEB_CLIENT_SECRET", ""),
        "kc-gate": stack.get("KEYCLOAK_GATE_CLIENT_SECRET", ""),
        "litellm-admin": stack.get("KEYCLOAK_LITELLM_CLIENT_SECRET", ""),
    }
    user = "ana@realm-test.invalid"
    if not kc.get("/users", params={"username": user, "exact": "true"}).json():
        kc.post(
            "/users",
            json={
                "username": user,
                "enabled": True,
                "email": user,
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
    name, password = f"realm-desk-{uuid.uuid4().hex[:6]}@example.com", uuid.uuid4().hex
    kc.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": name,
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
    assert claims.get("email", "").endswith("@example.com")


# --- Passkeys (main sign-in) and realm-sync: the shipped realm file applied to a running realm ---

CHECKSUM = "de.adorsys.keycloak.config.import-checksum-default"


def _tree(kc: httpx.Client, flow: str = "keyconnect browser") -> list[tuple]:
    """A flow of the realm: (depth, authenticator or sub-flow, requirement, config) in order."""
    out = []
    for e in kc.get(f"/authentication/flows/{quote(flow)}/executions").json():
        cfg = e.get("authenticationConfig")
        conf = kc.get(f"/authentication/config/{cfg}").json()["config"] if cfg else None
        out.append((e["level"], e.get("providerId") or e["displayName"], e["requirement"], conf))
    return out


def test_passkeys_on_with_the_step_up_flow(kc):
    """Passkeys are Keycloak's own (passwordless policy, passkeys on, autofill on the sign-in form): user verification
    and a discoverable key required, RP ID = the configured domain. Level 1 is one check (passkey or password, never a
    code); level 2 is a passkey on its own, or a password plus a code (asked by the gate once per period)."""
    realm = kc.get("").json()
    assert realm["webAuthnPolicyPasswordlessPasskeysEnabled"] is True
    assert realm["webAuthnPolicyPasswordlessUserVerificationRequirement"] == "required"
    assert realm["webAuthnPolicyPasswordlessResidentKey"] == "required"
    assert realm["webAuthnPolicyPasswordlessRpId"] == urlsplit(PROXY).hostname
    assert kc.get("/authentication/required-actions/webauthn-register-passwordless").json()["enabled"] is True
    tree = _tree(kc)
    # level 1 is one check, a passkey or a password, never a code (group-admins-and-admin-plugin 8.3)
    i = tree.index((1, "keyconnect level 1", "CONDITIONAL", None))
    assert [t[1] for t in tree[i + 1 : i + 3]] == ["conditional-level-of-authentication", "auth-username-password-form"]
    assert tree[i + 3][:2] == (1, "keyconnect level 2")
    assert not [t for t in tree if t[1] == "keyconnect level 1 otp"]
    assert realm["displayName"] == f"KeyConnect ({urlsplit(PROXY).hostname})"  # the TOTP issuer names the install
    for cid in ("kc-web", "kc-desktop", "kc-gate", "litellm-admin"):  # no acr_values: one check (level 1)
        client = kc.get("/clients", params={"clientId": cid}).json()[0]
        assert client["attributes"]["default.acr.values"] == "pwd", cid
    either = {"credentials": "webauthn-passwordless##otp", "included": "false"}
    i = tree.index((2, "keyconnect level 2 done", "CONDITIONAL", None))
    assert tree[i + 1 : i + 11] == [
        (3, "conditional-credential", "REQUIRED", {**either, "included": "true"}),
        (3, "allow-access-authenticator", "REQUIRED", None),
        (2, "keyconnect level 2 factor", "CONDITIONAL", None),
        (3, "conditional-credential", "REQUIRED", either),
        (3, "conditional-user-configured", "REQUIRED", None),
        (3, "auth-otp-form", "ALTERNATIVE", None),
        (3, "webauthn-authenticator-passwordless", "ALTERNATIVE", None),
        (2, "keyconnect level 2 enrol", "CONDITIONAL", None),
        (3, "conditional-credential", "REQUIRED", either),
        (3, "auth-otp-form", "REQUIRED", None),
    ]


def _sign_up_records_level_1(kc: httpx.Client) -> bool:
    """easy-first-sign-in D4: sign-up is the form (password required), then level 1 only."""
    level_1 = {"loa-condition-level": "1", "loa-max-age": "36000"}
    flow = kc.get("").json()["registrationFlow"]
    return flow == "keyconnect registration" and _tree(kc, flow) == [
        (0, "registration-page-form", "REQUIRED", None),
        (1, "registration-user-creation", "REQUIRED", None),
        (1, "registration-password-action", "REQUIRED", None),
        (0, "keyconnect registration level 1", "CONDITIONAL", None),
        (1, "conditional-level-of-authentication", "REQUIRED", level_1),
        (1, "allow-access-authenticator", "REQUIRED", None),
    ]


def test_sign_up_records_level_1(kc):
    assert _sign_up_records_level_1(kc)


def test_sign_up_is_never_a_second_check(kc):
    """A sign-up through a sign-in that asks for level 2 (`acr_values=mfa`, as the admin gate) ends at level 1, and the
    new session does not reach level 2 silently: Keycloak sets up an authenticator app first, no code for the client."""
    name, password = f"realm-up-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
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
        "acr_values": "mfa",
    }
    with httpx.Client(timeout=30) as b:

        def cookies() -> dict[str, str]:  # Secure cookies over http in tests
            return {"Cookie": "; ".join(f"{c.name}={c.value}" for c in b.cookies.jar)}

        page = b.get(f"{base}/auth", params={**query, "prompt": "create"}, follow_redirects=True)
        m = re.search(r'id="kc-register-form"[^>]*action="([^"]+)"', page.text)
        assert m, page.text[:500]
        form = {
            "username": name,
            "email": f"{name}@example.com",
            "firstName": "Nora",
            "lastName": "Test",
            "password": password,
            "password-confirm": password,
        }
        done = b.post(html.unescape(m.group(1)), data=form, headers=cookies())
        assert done.status_code == 302 and done.headers["Location"].startswith(redirect), done.text[-500:]
        tok = b.post(
            f"{base}/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "kc-desktop",
                "code": parse_qs(urlsplit(done.headers["Location"]).query)["code"][0],
                "redirect_uri": redirect,
                "code_verifier": verifier,
            },
        )
        tok.raise_for_status()
        payload = tok.json()["id_token"].split(".")[1]
        assert json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["acr"] == "pwd"
        again = b.get(f"{base}/auth", params=query, headers=cookies())
        assert "execution=CONFIGURE_TOTP" in again.headers["Location"], again.headers["Location"]


def _realm_sync() -> None:
    subprocess.run([*COMPOSE, "run", "--rm", "--no-deps", "realm-sync"], check=True, cwd=ROOT, capture_output=True)


def _snapshot(kc: httpx.Client, uid: str) -> dict:
    return {
        "realm": kc.get("").json(),
        "flow": kc.get("/authentication/flows/keyconnect%20browser/executions").json(),
        "user": kc.get(f"/users/{uid}").json(),
        "credentials": kc.get(f"/users/{uid}/credentials").json(),
        "groups": kc.get(f"/users/{uid}/groups").json(),
    }


def test_realm_sync_updates_an_existing_realm_and_keeps_its_users(stack):
    """An existing realm (Keycloak imports the file only on its first start) from before passkeys and with Keycloak's
    own registration flow, with a user in a group: realm-sync (keycloak-config-cli, run on every `up`) brings the policy
    and flows, the user, its password and group stay; a second run changes nothing."""
    kc = _admin(stack)
    kc.put("", json={**kc.get("").json(), "registrationEmailAsUsername": False}).raise_for_status()  # usernames then
    name = f"realm-sync-{uuid.uuid4().hex[:6]}"
    made = kc.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@example.com",
            "emailVerified": True,
            "firstName": "Ana",
            "lastName": "Test",
            "credentials": [{"type": "password", "value": "pw-Realm-sync-1", "temporary": False}],
        },
    )
    made.raise_for_status()
    uid = made.headers["Location"].rsplit("/", 1)[1]
    kc.post("/groups", json={"name": f"{name}-team"}).raise_for_status()
    gid = kc.get("/groups", params={"search": f"{name}-team", "exact": "true"}).json()[0]["id"]
    kc.put(f"/users/{uid}/groups/{gid}").raise_for_status()  # a Keycloak group (KeyConnect ignores it)
    # the realm as an older release left it: passkeys off, no level 2 passkey step, another file's checksum
    realm = kc.get("").json()
    realm["attributes"][CHECKSUM] = "an-older-realm-file"
    older = {"webAuthnPolicyPasswordlessPasskeysEnabled": False, "registrationFlow": "registration"}
    kc.put("", json={**realm, **older}).raise_for_status()
    sign_up = next(f for f in kc.get("/authentication/flows").json() if f["alias"] == "keyconnect registration")
    kc.delete(f"/authentication/flows/{sign_up['id']}").raise_for_status()
    flow = kc.get("/authentication/flows/keyconnect%20browser/executions").json()
    step = next(e for e in flow if e["displayName"] == "keyconnect level 2 factor")
    kc.delete(f"/authentication/executions/{step['id']}").raise_for_status()
    old_otp = {"alias": "keyconnect level 1 otp", "type": "basic-flow", "provider": "registration-page-form"}
    kc.post("/authentication/flows/keyconnect%20level%201/executions/flow", json=old_otp).raise_for_status()
    before = _snapshot(kc, uid)
    assert before["realm"]["webAuthnPolicyPasswordlessPasskeysEnabled"] is False
    assert before["realm"]["registrationEmailAsUsername"] is False and before["user"]["username"] == name

    _realm_sync()
    kc = _admin(stack)  # a run outlasts the admin token
    after = _snapshot(kc, uid)
    assert after["realm"]["webAuthnPolicyPasswordlessPasskeysEnabled"] is True
    assert after["realm"]["registrationEmailAsUsername"] is True  # sign-up no longer asks for a username
    for typed in (name, f"{name}@example.com"):  # who has another username keeps it, and signs in with either
        Browser().sign_in(typed, "pw-Realm-sync-1")
    assert (2, "keyconnect level 2 factor", "CONDITIONAL", None) in _tree(kc)
    assert _sign_up_records_level_1(kc)
    assert not [t for t in _tree(kc) if t[1] == "keyconnect level 1 otp"]  # a realm from before 8.3 loses the code
    # Keycloak's admin API now shows the email as the username; the stored one stays (signed in with it above)
    assert after["user"] == {**before["user"], "username": before["user"]["email"]}
    assert after["credentials"] == before["credentials"]
    assert [g["id"] for g in after["groups"]] == [gid]
    assert kc.get(f"/groups/{gid}").status_code == 200

    _realm_sync()  # unchanged file: nothing to do
    assert _snapshot(_admin(stack), uid) == after
