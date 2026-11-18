"""Internal: events from the `keyconnect-events` Keycloak SPI (identity). WP-sync.

Header `X-KeyConnect-Signature: sha256=<hex HMAC-SHA256(body, KEYCONNECT_EVENTS_HMAC_SECRET)>`; a missing
or bad signature is 401 and logged. An accepted event only triggers a re-read of that user (or group)
from the Keycloak admin API, so a replay is harmless. Caddy answers 404 for `/internal/*`.
The re-read runs after the 202 so a slow LiteLLM never blocks Keycloak.
"""

import logging
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel

from .. import settings
from ..errors import ERROR_RESPONSES, Code, KeyConnectError
from ..identity import service, signature
from ..security import alerts

router = APIRouter(tags=["internal"], responses=ERROR_RESPONSES)
log = logging.getLogger("keyconnect.identity")

USER_EVENTS = {"group_membership", "user_disabled", "user_enabled", "user_deleted", "role_change"}


class KeycloakEvent(BaseModel):
    type: Literal[
        "group_membership",
        "user_disabled",
        "user_enabled",
        "user_deleted",
        "role_change",
        "group_deleted",
        "group_changed",
        "admin_event",
        "login_error",
    ]
    realm: str
    time_ms: int
    user_id: str | None = None
    group_id: str | None = None
    client_id: str | None = None  # login_error: bursts on kc-gate raise an operator alert
    actor_id: str | None = None  # admin events: the Keycloak admin's user id (audit actor, 10.72)
    details: dict[str, str] = {}  # admin_event: operation, resource path (audited); never credentials


async def _apply(event: KeycloakEvent) -> None:
    sync = service.get()
    try:
        if event.type in USER_EVENTS and event.user_id:
            await sync.user(event.user_id, actor=event.actor_id)
        elif event.type == "login_error":  # WP-websec (kc-gate burst alert)
            await alerts.login_error(event.client_id, event.time_ms)
        elif event.type in ("group_changed", "group_deleted"):
            await sync.groups(actor=event.actor_id)
            if event.type == "group_deleted" and event.group_id:
                await sync.group_members_resync(event.group_id, actor=event.actor_id)
    except Exception:
        log.exception("keycloak event %s not applied; the 5-minute sync will", event.type)


@router.post("/internal/keycloak-events", status_code=202, response_model=None)
async def keycloak_event(event: KeycloakEvent, request: Request, background: BackgroundTasks) -> None:
    raw = await request.body()
    secret = (settings.load().events_hmac_secret or "").encode()
    if not signature.verify(secret, raw, request.headers.get(signature.HEADER)):
        log.warning(
            "rejected keycloak event: bad or missing signature from %s", request.client.host if request.client else "?"
        )
        raise KeyConnectError(401, Code.INVALID_SIGNATURE, "Invalid event signature")
    background.add_task(_apply, event)
