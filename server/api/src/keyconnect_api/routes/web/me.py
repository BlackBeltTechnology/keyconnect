"""Browser class: the signed-in user, signed-in devices, old `/api` path. WP-websec."""

import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ...auth import WebUser, web_csrf
from ...errors import not_implemented
from ..common import Group

router = APIRouter()


class Me(BaseModel):
    user_id: str
    name: str
    email: str | None
    group: Group | None  # None: no group, or 2+ groups (`group_state`)
    group_state: str  # one|none|many
    is_admin: bool  # adds the "All groups" metrics scope; nothing else
    csrf_token: str  # send as `X-CSRF-Token` on POST/PUT/PATCH/DELETE
    open_asks: int  # "Answer in the desktop app"


class DeviceOut(BaseModel):
    id: uuid.UUID
    label: str
    app_version: str | None
    created_at: str
    last_seen_at: str


@router.get("/api", include_in_schema=False)
def old_api_page() -> RedirectResponse:
    return RedirectResponse("/api-access", status_code=301)


@router.get("/api/web/me")
def me(who: WebUser) -> Me:
    raise not_implemented()


@router.get("/api/web/devices")
def devices(who: WebUser) -> list[DeviceOut]:
    raise not_implemented()


@router.delete("/api/web/devices/{device_id}", status_code=204, dependencies=[Depends(web_csrf)])
def revoke_device(device_id: uuid.UUID, who: WebUser) -> None:
    """Deletes that offline session in Keycloak; only the caller's own devices (else 404)."""
    raise not_implemented()
