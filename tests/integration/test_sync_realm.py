"""L2: the `keyconnect` realm export imported at Keycloak start (tasks 5.1, 5.16).

Reads the realm through the Keycloak admin API (bootstrap admin of `master`, test port only).
"""

import httpx
import pytest
from kcstack import KEYCLOAK_ADMIN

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
                "credentials": [{"type": "password", "value": "pw-Realm-1", "temporary": False}],
            },
        ).raise_for_status()
    data = {"grant_type": "password", "client_id": client_id, "username": user, "password": "pw-Realm-1"}
    if client_id in secrets:
        data["client_secret"] = secrets[client_id]
    r = httpx.post(f"{KEYCLOAK_ADMIN}/realms/{REALM}/protocol/openid-connect/token", data=data)
    assert r.status_code in (400, 401), r.text
    assert r.json()["error"] == "unauthorized_client"
    assert "access_token" not in r.json()
