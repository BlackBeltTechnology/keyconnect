"""Desktop class: the signed-in user, device label, notification switches, sign-out. WP-websec."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ...auth import AppUser
from ...db import models
from ...errors import unauthenticated, unavailable
from ...security import devices as device_mod
from ...security import runtime
from ...security.oidc import KeycloakUnavailable
from ..common import Group, StrictBody

router = APIRouter()


class NotificationPrefs(StrictBody):
    asks: bool = True  # someone asks for tokens
    answers: bool = True  # someone answers my ask
    login_expiry: bool = True  # "A login is about to expire"
    gift_almost_gone: bool = False  # "Tokens someone gives you are almost gone"
    running_low: bool = True  # "Running low": the best item before the spare tokens has 15% or less left


class AppMe(BaseModel):
    user_id: str
    name: str
    email: str | None
    group: Group | None
    group_state: str
    notifications: NotificationPrefs


class DeviceIn(StrictBody):
    label: str = Field(min_length=1, max_length=64)  # OS computer name by default
    app_version: str


class DeviceRegistered(BaseModel):
    device_id: uuid.UUID


def _prefs(raw: dict | None) -> NotificationPrefs:
    known = NotificationPrefs.model_fields
    return NotificationPrefs(**{k: bool(v) for k, v in (raw or {}).items() if k in known})


@router.get("/api/app/me")
async def me(who: AppUser) -> AppMe:
    async with runtime.get().db() as db:
        user = await db.get(models.User, who.user_id)
        if user is None:
            raise unauthenticated()
        group = await db.get(models.Group, who.group_id) if who.group_id else None
    return AppMe(
        user_id=who.user_id,
        name=user.display_name or user.username,
        email=user.email,
        group=Group(id=group.id, name=group.name) if group else None,
        group_state=who.group_state,
        notifications=_prefs(user.notification_prefs),
    )


@router.put("/api/app/me/notifications")
async def set_notifications(body: NotificationPrefs, who: AppUser) -> NotificationPrefs:
    async with runtime.get().db() as db:
        user = await db.get(models.User, who.user_id)
        if user is None:
            raise unauthenticated()
        user.notification_prefs = body.model_dump()
        await db.commit()
    return body


@router.put("/api/app/device")
async def register_device(body: DeviceIn, who: AppUser) -> DeviceRegistered:
    """Called after each sign-in; the label shows in the web client's devices list."""
    if not who.session_id:
        raise unauthenticated()
    rt = runtime.get()
    now = datetime.fromtimestamp(await rt.now(), UTC)
    async with rt.db() as db:
        dev = (
            await db.execute(select(models.Device).where(models.Device.keycloak_session_id == who.session_id))
        ).scalar_one_or_none()
        if dev is None or dev.user_id != who.user_id:
            if dev is not None:  # a session id never moves between users; refuse rather than relabel
                raise unauthenticated()
            dev = models.Device(
                user_id=who.user_id, keycloak_session_id=who.session_id, label=body.label, created_at=now
            )
            db.add(dev)
        dev.label, dev.app_version, dev.last_seen_at = body.label, body.app_version, now
        await db.commit()
        return DeviceRegistered(device_id=dev.id)


@router.post("/api/app/signout", status_code=204)
async def signout(who: AppUser) -> None:
    """Revokes this app's Keycloak offline session."""
    rt = runtime.get()
    async with rt.db() as db:
        dev = (
            (
                await db.execute(select(models.Device).where(models.Device.keycloak_session_id == who.session_id))
            ).scalar_one_or_none()
            if who.session_id
            else None
        )
        if dev is None:  # signed in but never registered: still end the offline session
            dev = models.Device(user_id=who.user_id, keycloak_session_id=who.session_id or "", label="Desktop app")
            if not who.session_id:
                return
            db.add(dev)
        try:
            await device_mod.revoke(rt, db, dev)
        except KeycloakUnavailable:
            raise unavailable() from None
