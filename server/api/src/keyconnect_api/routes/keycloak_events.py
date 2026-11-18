"""Internal: events from the `keyconnect-events` Keycloak SPI (identity). WP-sync.

Header `X-KeyConnect-Signature: sha256=<hex HMAC-SHA256(body, KEYCONNECT_EVENTS_HMAC_SECRET)>`; a missing
or bad signature is 401 and logged. An accepted event only triggers a re-read of that user (or group)
from the Keycloak admin API, so a replay is harmless. Caddy answers 404 for `/internal/*`.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ..errors import ERROR_RESPONSES, not_implemented

router = APIRouter(tags=["internal"], responses=ERROR_RESPONSES)


class KeycloakEvent(BaseModel):
    type: Literal["group_membership", "user_disabled", "user_enabled", "user_deleted", "role_change",
                  "group_deleted", "group_changed", "admin_event", "login_error"]
    realm: str
    time_ms: int
    user_id: str | None = None
    group_id: str | None = None
    client_id: str | None = None  # login_error: bursts on kc-gate raise an operator alert
    details: dict[str, str] = {}  # admin_event: operation, resource path (audited); never credentials


@router.post("/internal/keycloak-events", status_code=202, response_model=None)
def keycloak_event(event: KeycloakEvent) -> None:
    raise not_implemented()
