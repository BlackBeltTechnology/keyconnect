"""Keycloak admin calls of the plugin's "Add people" and "Set a temporary password" (admin-plugin, design D21) and of
the `admin-password` job, the only Keycloak admin writes KeyConnect makes: through the `kc-sessions` service account
(realm-management `manage-users`). No other user data goes to Keycloak; names, emails and passwords are the person's
own after the first sign-in.
"""

import secrets
import string
from typing import Any

import httpx

from ..security.oidc import KeycloakUnavailable
from ..security.runtime import Runtime
from ..security.second_check import SECOND_CHECK_TYPES

_ALPHABET = "".join(c for c in string.ascii_letters + string.digits if c not in "0OIl1")


def temporary_password(n: int = 16) -> str:
    """16 characters from an unambiguous alphabet (~92 bits); the person must change it at the first sign-in."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(n))


async def _admin(rt: Runtime) -> tuple[str, dict[str, str]]:
    s = rt.settings
    tok = await rt.oidc.client_credentials(s.sessions_client_id, s.require("sessions_client_secret"))
    base = f"{s.keycloak_url.rstrip('/')}/admin/realms/{s.keycloak_realm}"
    return base, {"Authorization": f"Bearer {tok['access_token']}"}


async def _call(rt: Runtime, method: str, path: str, **kw: object) -> httpx.Response:
    base, headers = await _admin(rt)
    try:
        return await rt.oidc.http.request(method, f"{base}{path}", headers=headers, **kw)  # type: ignore[arg-type]
    except httpx.HTTPError as e:
        raise KeycloakUnavailable(type(e).__name__) from e


async def get_by_email(rt: Runtime, email: str) -> dict[str, Any] | None:
    """The Keycloak user with exactly this email, or None."""
    r = await _call(rt, "GET", "/users", params={"email": email, "exact": "true", "briefRepresentation": "true"})
    if r.status_code != 200:
        raise KeycloakUnavailable(f"user lookup {r.status_code}")
    for u in r.json():
        if str(u.get("email", "")).lower() == email.lower():
            return dict(u)
    return None


async def find_by_email(rt: Runtime, email: str) -> str | None:
    u = await get_by_email(rt, email)
    return str(u["id"]) if u else None


async def delete_user(rt: Runtime, user_id: str) -> None:
    r = await _call(rt, "DELETE", f"/users/{user_id}")
    if r.status_code not in (200, 204):
        raise KeycloakUnavailable(f"user delete {r.status_code}")


async def create_user(rt: Runtime, *, email: str, name: str, password: str) -> str:
    """A verified, enabled user with a temporary password (Keycloak makes them choose their own at sign-in)."""
    first, _, last = name.strip().partition(" ")
    body = {
        "username": email,
        "email": email,
        "emailVerified": True,
        "enabled": True,
        "firstName": first,
        "lastName": last,
        "credentials": [{"type": "password", "value": password, "temporary": True}],
    }
    r = await _call(rt, "POST", "/users", json=body)
    if r.status_code == 409:
        raise LookupError("exists")
    if r.status_code != 201:
        raise KeycloakUnavailable(f"user create {r.status_code}")
    return r.headers["location"].rstrip("/").rsplit("/", 1)[1]


async def remove_second_checks(rt: Runtime, user_id: str) -> None:
    """Every passkey and authenticator app of the user (lost with the device)."""
    r = await _call(rt, "GET", f"/users/{user_id}/credentials")
    if r.status_code != 200:
        raise KeycloakUnavailable(f"credentials {r.status_code}")
    for c in r.json():
        if c.get("type") in SECOND_CHECK_TYPES:
            d = await _call(rt, "DELETE", f"/users/{user_id}/credentials/{c['id']}")
            if d.status_code not in (200, 204):
                raise KeycloakUnavailable(f"credential delete {d.status_code}")


async def sign_out(rt: Runtime, user_id: str) -> None:
    """Ends the user's Keycloak browser sessions, so a lost device cannot come back in without signing in."""
    r = await _call(rt, "POST", f"/users/{user_id}/logout")
    if r.status_code not in (200, 204):
        raise KeycloakUnavailable(f"logout {r.status_code}")


async def set_temporary_password(rt: Runtime, user_id: str, password: str) -> None:
    r = await _call(
        rt, "PUT", f"/users/{user_id}/reset-password", json={"type": "password", "value": password, "temporary": True}
    )
    if r.status_code not in (200, 204):
        raise KeycloakUnavailable(f"reset password {r.status_code}")
