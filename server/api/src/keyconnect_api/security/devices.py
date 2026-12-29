"""Signed-in devices (desktop offline sessions): revoke = delete the Keycloak offline session + mark revoked.

Keycloak calls use the `kc-sessions` service account (realm-management `manage-users` only; `kc-sync` stays
read-only). A revoked device's tokens are refused at once by `auth.app_principal`; the open event stream is
told through `Channel.SESSIONS`.
"""

from datetime import UTC, datetime

import httpx
from keyconnect_plugin.events import Channel, publish_payload
from keyconnect_plugin.ledger import client as ledger_client
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Device
from .oidc import KeycloakUnavailable
from .runtime import Runtime


async def delete_offline_session(rt: Runtime, keycloak_sid: str) -> None:
    s = rt.settings
    tok = await rt.oidc.client_credentials(s.sessions_client_id, s.require("sessions_client_secret"))
    url = f"{s.keycloak_url.rstrip('/')}/admin/realms/{s.keycloak_realm}/sessions/{keycloak_sid}"
    try:
        r = await rt.oidc.http.delete(
            url, params={"isOffline": "true"}, headers={"Authorization": f"Bearer {tok['access_token']}"}
        )
    except httpx.HTTPError as e:
        raise KeycloakUnavailable(type(e).__name__) from e
    if r.status_code not in (200, 204, 404):  # 404: already gone
        raise KeycloakUnavailable(f"session delete {r.status_code}")


async def revoke(rt: Runtime, db: AsyncSession, device: Device) -> None:
    """Deletes the offline session in Keycloak, marks the device revoked and commits, then tells the streams
    (their re-check reads `revoked_at`, so it must be committed first)."""
    await delete_offline_session(rt, device.keycloak_session_id)
    device.revoked_at = datetime.fromtimestamp(await rt.now(), UTC)
    await db.commit()
    await ledger_client.publish(
        rt.redis,
        Channel.SESSIONS,
        publish_payload(session_id=device.keycloak_session_id, user_id=device.user_id, reason="revoked"),
    )


async def end_user(rt: Runtime, user_id: str) -> None:
    """Suspension (membership, keyconnect-owns-membership D5): every KeyConnect web and gate session of the user ends,
    every desktop offline session is deleted in Keycloak (kc-sessions) and its device marked revoked, and open event
    streams are told. A Keycloak failure leaves that device for the next attempt (the user is refused anyway: every
    request reads the suspended status)."""
    from sqlalchemy import select

    from . import sessions

    async with rt.db() as db:
        await sessions.revoke_keycloak(rt, db, keycloak_sid=None, user_id=user_id)
        await db.commit()
        rows = (
            await db.execute(select(Device).where(Device.user_id == user_id, Device.revoked_at.is_(None)))
        ).scalars()
        failed: list[str] = []
        for device in list(rows):
            try:
                await revoke(rt, db, device)
            except KeycloakUnavailable as e:
                failed.append(f"{device.id}: {e}")
    await ledger_client.publish(rt.redis, Channel.SESSIONS, publish_payload(user_id=user_id, reason="suspended"))
    if failed:
        raise KeycloakUnavailable("offline sessions not deleted: " + "; ".join(failed))
