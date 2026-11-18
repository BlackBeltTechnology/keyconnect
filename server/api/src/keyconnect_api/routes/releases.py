"""Installers and app updates (release-deployment). WP-release.

- `/updates/latest.json`: Tauri update manifest built at runtime with this server's URLs (public, never 426).
- `/updates/<version>/<file>`: update files and their `.sig` (public).
- `/downloads/<version>/<file>?expires=&sig=`: installers through 5-minute signed URLs plus a session.
- `/api/web/downloads`: the installer set of the current version with fresh signed URLs (browser class).
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ..auth import WebUser
from ..errors import ERROR_RESPONSES, not_implemented

router = APIRouter(tags=["releases"], responses=ERROR_RESPONSES)


class UpdatePlatform(BaseModel):
    signature: str
    url: str


class UpdateManifest(BaseModel):
    """Tauri v2 static manifest shape; keys of `platforms` like `darwin-aarch64`, `windows-x86_64`."""

    version: str
    notes: str = ""
    pub_date: str
    platforms: dict[str, UpdatePlatform]


class Installer(BaseModel):
    os: Literal["macos", "windows", "linux"]
    arch: Literal["universal", "x64", "arm64"]
    format: Literal["dmg", "msi", "AppImage", "deb", "rpm"]
    file_name: str
    size_bytes: int
    sha256: str
    url: str  # signed, 5 minutes
    signature_url: str | None  # detached GPG signature (.deb, AppImage)


class Downloads(BaseModel):
    version: str
    installers: list[Installer]
    gpg_fingerprint: str
    gpg_public_key_url: str


@router.get("/updates/latest.json")
def update_manifest() -> UpdateManifest:
    raise not_implemented()


@router.get("/updates/{version}/{filename}", response_model=None)
def update_file(version: str, filename: str) -> None:
    raise not_implemented()


@router.get("/downloads/{version}/{filename}", response_model=None)
def installer_file(version: str, filename: str, expires: int, sig: str) -> None:
    """Checks signature, expiry and a valid web session (401/403 otherwise)."""
    raise not_implemented()


@router.get("/api/web/downloads")
def downloads(who: WebUser) -> Downloads:
    raise not_implemented()
