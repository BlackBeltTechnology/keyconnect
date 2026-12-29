"""Realm admins' second check (group-admins-and-admin-plugin D19 revised, web-security "Admins confirm a second check
once per period"): the record, and the notice when an admin set up a new one.

Keycloak keeps the credentials; KeyConnect keeps when each realm admin last passed a level-2 gate sign-in
(`users.second_check_at`). A lost second check is recovered on the server (`jobs admin-password
--lost-second-check`) and a new authenticator or passkey: every other active realm admin is told by email (where a
mail server is set) and the event is audited ("Lost second check"). A Keycloak or mail failure never blocks the sign-in.
"""

import logging
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit, mail
from ..db.models import Role, User
from ..identity.store import ACTIVE, ADMIN
from ..settings import MissingSetting
from .gate import MAX_AUTH_AGE_S
from .oidc import GrantRejected, KeycloakUnavailable
from .runtime import Runtime

log = logging.getLogger("keyconnect.gate")
UNREADABLE = (KeycloakUnavailable, GrantRejected, MissingSetting, ValueError, KeyError)
SECOND_CHECK_TYPES = {"otp": "otp", "webauthn-passwordless": "passkey", "webauthn": "passkey"}


async def _credentials(rt: Runtime, user_id: str) -> list[dict]:
    """The user's Keycloak credentials (metadata only, no secrets) through the `kc-sessions` service account."""
    s = rt.settings
    tok = await rt.oidc.client_credentials(s.sessions_client_id, s.require("sessions_client_secret"))
    url = f"{s.keycloak_url.rstrip('/')}/admin/realms/{s.keycloak_realm}/users/{user_id}/credentials"
    try:
        r = await rt.oidc.http.get(url, headers={"Authorization": f"Bearer {tok['access_token']}"})
    except httpx.HTTPError as e:
        raise KeycloakUnavailable(type(e).__name__) from e
    if r.status_code != 200:
        raise KeycloakUnavailable(f"credentials {r.status_code}")
    return [c for c in r.json() if isinstance(c, dict)]


async def has_second_check(rt: Runtime, user_id: str) -> bool:
    """The user has an authenticator app or a passkey, or their credentials cannot be read (then the caller skips what
    Keycloak would ask it for)."""
    try:
        return any(c.get("type") in SECOND_CHECK_TYPES for c in await _credentials(rt, user_id))
    except UNREADABLE as e:
        log.warning("could not read the credentials of user %s: %s", user_id, e)
        return True


def new_kinds(creds: list[dict], previous: datetime | None, now: float) -> list[str]:
    """Second-check kinds (otp, passkey) created after the previous record; without one, within the gate's 12 h
    sign-in age (a check set up in this sign-in, not one that existed before the record did)."""
    since = previous.timestamp() if previous is not None else now - MAX_AUTH_AGE_S
    return sorted(
        {
            SECOND_CHECK_TYPES[c["type"]]
            for c in creds
            if c.get("type") in SECOND_CHECK_TYPES and float(c.get("createdDate") or 0) / 1000 > since
        }
    )


async def admin_emails(db: AsyncSession, but: str | None = None) -> list[str]:
    """The confirmed email addresses of the active realm admins, without `but`."""
    q = (
        select(User.email)
        .join(Role, Role.user_id == User.id)
        .where(
            Role.role == ADMIN,
            Role.group_id.is_(None),
            User.status == ACTIVE,
            User.email_verified,
            User.id != (but or ""),
        )
    )
    return sorted({e for e in (await db.execute(q)).scalars() if e})


async def announce_if_new(rt: Runtime, user_id: str, previous: datetime | None, now: float, origin: str) -> None:
    """After a level-2 gate sign-in: when the admin set up a new second check, email every other active realm admin
    and audit `second_check.set_up` (kinds, how many were told)."""
    try:
        kinds = new_kinds(await _credentials(rt, user_id), previous, now)
    except UNREADABLE as e:
        log.warning("could not read the second check credentials of admin %s: %s", user_id, e)
        return
    if not kinds:
        return
    async with rt.db() as db:
        me = await db.get(User, user_id)
        others = await admin_emails(db, but=user_id)
        name = (me.display_name if me else "") or user_id
        told = 0
        if not others:
            pass
        elif not mail.configured(rt.settings):
            log.warning(
                "admin %s set up a new second check; no mail server, %d realm admins not emailed", user_id, len(others)
            )
        else:
            when = datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%d %H:%M UTC")
            body = (
                f"{name} set up a new second check (an authenticator app or a passkey) for the KeyConnect admin site"
                f" {origin} on {when}.\n\nThis happens after a lost phone or laptop."
                f" If {name} did not expect it, suspend {name} in KeyConnect (People) and check the audit log."
            )
            for to in others:
                try:
                    told += int(await mail.send(rt.settings, to, f"{name} set up a new second check", body))
                except Exception as e:  # one failed address must not stop the others or the sign-in
                    log.warning("second check notice for admin %s not sent: %s", user_id, type(e).__name__)
        audit.record(
            db,
            actor=user_id,
            action="second_check.set_up",
            source="gate",
            object_type="user",
            object_id=user_id,
            after={"kinds": kinds, "told": told},
        )
        await db.commit()
