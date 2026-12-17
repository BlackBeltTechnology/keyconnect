"""One-time realm cleanup of keyconnect-owns-membership (D9, D3), run by the realm-sync module before the realm file.

realm-sync applies the realm file with `no-delete`, so what the file no longer has must be deleted by name: the
realm roles `keyconnect-admin` and `keyconnect-group-admin` and the `kc-sync` client (its service account goes with
it). While registration is still off (the 0.4.0 realm), every existing user with an email gets `emailVerified=true`:
they were vetted by the 0.4.0 admins, and the new realm's `verifyEmail` must not lock them out. Once realm-sync has
turned registration on, a re-run verifies nobody (sign-ups verify their own email). Idempotent; logs what it did.
The migration (0006) has already copied the role holders into KeyConnect's records.

`python -m keyconnect_api.jobs realm-cleanup` (env KEYCLOAK_URL incl. `/auth`, KEYCLOAK_REALM, KEYCLOAK_USER,
KEYCLOAK_PASSWORD: the master-realm bootstrap admin realm-sync uses).
"""

import logging
from typing import Any

import httpx

log = logging.getLogger("keyconnect.realm_cleanup")
OLD_ROLES = ("keyconnect-admin", "keyconnect-group-admin")
OLD_CLIENTS = ("kc-sync",)
PAGE = 100


async def cleanup(http: httpx.AsyncClient, base: str, realm: str, user: str, password: str) -> dict[str, int]:
    tok = await http.post(
        f"{base}/realms/master/protocol/openid-connect/token",
        data={"grant_type": "password", "client_id": "admin-cli", "username": user, "password": password},
    )
    tok.raise_for_status()
    h = {"Authorization": f"Bearer {tok.json()['access_token']}"}
    admin = f"{base}/admin/realms/{realm}"
    report = {"roles_deleted": 0, "clients_deleted": 0, "users_verified": 0}

    rep = await http.get(admin, headers=h)
    if rep.status_code == 404:  # a fresh external Keycloak: realm-sync creates the realm from the file
        log.info("realm cleanup: realm %s does not exist yet, nothing to clean", realm)
        return report
    rep.raise_for_status()
    if not rep.json().get("registrationAllowed"):
        first = 0
        while True:
            page = await http.get(f"{admin}/users", params={"first": first, "max": PAGE}, headers=h)
            page.raise_for_status()
            users: list[dict[str, Any]] = page.json()
            for u in users:
                if u.get("email") and not u.get("emailVerified"):
                    r = await http.put(f"{admin}/users/{u['id']}", json={"emailVerified": True}, headers=h)
                    r.raise_for_status()
                    report["users_verified"] += 1
            if len(users) < PAGE:
                break
            first += PAGE
    for name in OLD_ROLES:
        r = await http.delete(f"{admin}/roles/{name}", headers=h)
        if r.status_code != 404:
            r.raise_for_status()
            report["roles_deleted"] += 1
    for client_id in OLD_CLIENTS:
        found = await http.get(f"{admin}/clients", params={"clientId": client_id}, headers=h)
        found.raise_for_status()
        for c in found.json():
            r = await http.delete(f"{admin}/clients/{c['id']}", headers=h)
            r.raise_for_status()
            report["clients_deleted"] += 1
    log.info("realm cleanup of %s: %s", realm, report)
    return report
