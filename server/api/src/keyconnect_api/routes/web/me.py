"""Browser class: the signed-in user, signed-in devices, old `/api` path. WP-websec."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select

from ...auth import WebUser, web_csrf
from ...db import models
from ...errors import Code, KeyConnectError, unauthenticated, unavailable
from ...security import devices as device_mod
from ...security import gate, runtime, sessions
from ...security.oidc import KeycloakUnavailable
from ..common import Group

router = APIRouter()


class Me(BaseModel):
    user_id: str
    name: str
    email: str | None
    group: Group | None  # the home group; None without one ("You need an invite")
    group_state: str  # one (home group) | none
    is_admin: bool  # adds the "All groups" metrics scope; nothing else
    is_group_admin: bool = False  # group admin of the home group: "My group" section, role "Group admin"
    csrf_token: str  # send as `X-CSRF-Token` on POST/PUT/PATCH/DELETE
    open_asks: int  # "Answer in the desktop app"
    groups: list[Group] | None = None  # admins only: every group (metrics "Group filter"); None for members
    litellm_admin_url: str | None = None  # admins only: LiteLLM's admin UI on the gateway host (signs in through SSO)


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
async def me(request: Request, who: WebUser) -> Me:
    rt = runtime.get()
    now = datetime.fromtimestamp(await rt.now(), UTC)
    async with rt.db() as db:
        user = await db.get(models.User, who.user_id)
        if user is None:
            raise unauthenticated()
        group = await db.get(models.Group, who.group_id) if who.group_id else None
        open_asks = await db.scalar(
            select(func.count())
            .select_from(models.Ask)
            .where(models.Ask.owner_id == who.user_id, models.Ask.status == "open", models.Ask.expires_at > now)
        )
        groups = None
        if who.is_admin:
            rows = await db.execute(
                select(models.Group.id, models.Group.name)
                .where(models.Group.deleted_at.is_(None))
                .order_by(models.Group.name)
            )
            groups = [Group(id=gid, name=name) for gid, name in rows]
    return Me(
        user_id=who.user_id,
        name=user.display_name or user.username,
        email=user.email,
        group=Group(id=group.id, name=group.name) if group else None,
        group_state=who.group_state,
        is_admin=who.is_admin,
        is_group_admin=bool(who.group_id and who.group_admin_of == who.group_id),
        csrf_token=sessions.csrf_token(rt, request.cookies.get(sessions.SESSION_COOKIE, "")),
        open_asks=int(open_asks or 0),
        groups=groups,
        litellm_admin_url=f"{gate.admin_origin(rt.settings, rt.settings.admin_hosts[0])}/ui/" if who.is_admin else None,
    )


@router.get("/api/web/devices")
async def devices(who: WebUser) -> list[DeviceOut]:
    async with runtime.get().db() as db:
        rows = (
            await db.execute(
                select(models.Device)
                .where(models.Device.user_id == who.user_id, models.Device.revoked_at.is_(None))
                .order_by(models.Device.last_seen_at.desc())
            )
        ).scalars()
        return [
            DeviceOut(
                id=d.id,
                label=d.label,
                app_version=d.app_version,
                created_at=d.created_at.isoformat(),
                last_seen_at=d.last_seen_at.isoformat(),
            )
            for d in rows
        ]


@router.delete("/api/web/devices/{device_id}", status_code=204, dependencies=[Depends(web_csrf)])
async def revoke_device(device_id: uuid.UUID, who: WebUser) -> None:
    """Deletes that offline session in Keycloak; only the caller's own devices (else 404)."""
    rt = runtime.get()
    async with rt.db() as db:
        dev = await db.get(models.Device, device_id)
        if dev is None or dev.user_id != who.user_id or dev.revoked_at is not None:
            raise KeyConnectError(404, Code.NOT_FOUND, "This device is not signed in")
        try:
            await device_mod.revoke(rt, db, dev)
        except KeycloakUnavailable:
            raise unavailable() from None
