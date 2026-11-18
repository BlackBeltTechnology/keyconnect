"""Desktop class: the signed-in user, device label, notification switches, sign-out. WP-websec."""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...auth import AppUser
from ...errors import not_implemented
from ..common import Group, StrictBody

router = APIRouter()


class NotificationPrefs(StrictBody):
    asks: bool = True  # someone asks for tokens
    answers: bool = True  # someone answers my ask
    login_expiry: bool = True  # "A login is about to expire"
    gift_almost_gone: bool = False  # "Tokens someone gives you are almost gone"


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


@router.get("/api/app/me")
def me(who: AppUser) -> AppMe:
    raise not_implemented()


@router.put("/api/app/me/notifications")
def set_notifications(body: NotificationPrefs, who: AppUser) -> NotificationPrefs:
    raise not_implemented()


@router.put("/api/app/device")
def register_device(body: DeviceIn, who: AppUser) -> DeviceRegistered:
    """Called after each sign-in; the label shows in the web client's devices list."""
    raise not_implemented()


@router.post("/api/app/signout", status_code=204)
def signout(who: AppUser) -> None:
    """Revokes this app's Keycloak offline session."""
    raise not_implemented()
