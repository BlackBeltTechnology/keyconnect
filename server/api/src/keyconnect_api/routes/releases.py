"""Installers and app updates (release-deployment). WP-release.

- `/updates/latest.json`: Tauri update manifest built at runtime with this server's URLs (public, never 426).
- `/updates/<version>/<file>`: update files and their `.sig`, `SHA256SUMS`, the GPG public key (public).
- `/downloads/<version>/<file>?expires=&sig=`: installers through 5-minute signed URLs plus a session.
- `/api/web/downloads`: the installer set of the current version with fresh signed URLs (browser class).

Files come from `KEYCONNECT_DOWNLOADS_DIR/<version>/` (filled by `installers-init` from the keyconnect-installers
image). Names are set by the release workflow: `KeyConnect_<version>_<arch>.<format>`, arch `universal` (macOS),
`x64`, `arm64`; update files `.app.tar.gz` (macOS), `.msi`, `.AppImage`, each with `<file>.sig`; detached GPG
signatures `<file>.asc` (.deb, AppImage); `SHA256SUMS`, `keyconnect-gpg.asc`, `gpg-fingerprint.txt`.
"""

import base64
import hashlib
import hmac
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..auth import WebUser
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, forbidden
from ..security import runtime

router = APIRouter(tags=["releases"], responses=ERROR_RESPONSES)

URL_TTL_S = 300
_INSTALLER = re.compile(
    r"^KeyConnect_(?P<v>[0-9A-Za-z.+-]+)_(?P<arch>universal|x64|arm64)\.(?P<fmt>dmg|msi|AppImage|deb|rpm)$"
)
_UPDATE = re.compile(r"^KeyConnect_[0-9A-Za-z.+-]+_(universal\.app\.tar\.gz|(x64|arm64)\.(msi|AppImage))(\.sig)?$")
_PUBLIC_EXTRA = {"SHA256SUMS", "keyconnect-gpg.asc"}
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]*$")
_OS = {"dmg": "macos", "msi": "windows", "AppImage": "linux", "deb": "linux", "rpm": "linux"}
# Tauri v2 platform keys -> update file suffix (the macOS universal bundle serves both architectures).
_PLATFORMS = {
    "darwin-aarch64": "universal.app.tar.gz",
    "darwin-x86_64": "universal.app.tar.gz",
    "windows-x86_64": "x64.msi",
    "windows-aarch64": "arm64.msi",
    "linux-x86_64": "x64.AppImage",
    "linux-aarch64": "arm64.AppImage",
}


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
    sha256sums_url: str = ""


def not_found() -> KeyConnectError:
    return KeyConnectError(404, Code.NOT_FOUND, "Not found")


def _release_dir(version: str) -> Path | None:
    if not _VERSION.match(version):
        return None
    d = Path(runtime.get().settings.downloads_dir) / version
    return d if d.is_dir() else None


def _file(version: str, filename: str) -> Path:
    d = _release_dir(version)
    if d is None or "/" in filename or filename.startswith("."):
        raise not_found()
    f = d / filename
    if not f.is_file():
        raise not_found()
    return f


def _sig(version: str, filename: str, expires: int) -> str:
    key = runtime.get().settings.require("download_url_secret").encode()
    mac = hmac.new(key, f"{version}/{filename}:{expires}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def _signed_url(version: str, filename: str, now: float) -> str:
    expires = int(now) + URL_TTL_S
    origin = runtime.get().settings.origin
    return f"{origin}/downloads/{version}/{filename}?expires={expires}&sig={_sig(version, filename, expires)}"


def _sums(d: Path) -> dict[str, str]:
    f = d / "SHA256SUMS"
    if not f.is_file():
        return {}
    pairs = (line.split(maxsplit=1) for line in f.read_text().splitlines())
    return {p[1].strip().lstrip("*"): p[0] for p in pairs if len(p) == 2}  # malformed lines ignored


@router.get("/updates/latest.json")
def update_manifest() -> UpdateManifest:
    s = runtime.get().settings
    d = _release_dir(s.version)
    platforms: dict[str, UpdatePlatform] = {}
    newest = 0.0
    for key, suffix in _PLATFORMS.items():
        name = f"KeyConnect_{s.version}_{suffix}"
        if d is None or not (d / name).is_file() or not (d / f"{name}.sig").is_file():
            continue
        sig = d / f"{name}.sig"
        newest = max(newest, sig.stat().st_mtime)
        platforms[key] = UpdatePlatform(signature=sig.read_text().strip(), url=f"{s.origin}/updates/{s.version}/{name}")
    if not platforms:
        raise not_found()
    pub_date = datetime.fromtimestamp(newest, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return UpdateManifest(version=s.version, pub_date=pub_date, platforms=platforms)


@router.get("/updates/{version}/{filename}", response_model=None)
def update_file(version: str, filename: str) -> FileResponse:
    if not (_UPDATE.match(filename) or filename in _PUBLIC_EXTRA):
        raise not_found()
    return FileResponse(_file(version, filename))


@router.get("/downloads/{version}/{filename}", response_model=None)
async def installer_file(version: str, filename: str, expires: int, sig: str, who: WebUser) -> FileResponse:
    """Checks signature, expiry and a valid web session (401/403 otherwise)."""
    if not hmac.compare_digest(sig, _sig(version, filename, expires)):
        raise forbidden("This download link is not valid")
    if await runtime.get().now() > expires:
        raise forbidden("This download link has expired; open the Desktop app page again")
    return FileResponse(_file(version, filename), filename=filename)


@router.get("/api/web/downloads")
async def downloads(who: WebUser) -> Downloads:
    rt = runtime.get()
    s = rt.settings
    now = await rt.now()
    d = _release_dir(s.version)
    installers: list[Installer] = []
    fingerprint = ""
    if d is not None:
        sums = _sums(d)
        fp = d / "gpg-fingerprint.txt"
        fingerprint = fp.read_text().strip() if fp.is_file() else ""
        for f in sorted(d.iterdir()):
            m = _INSTALLER.match(f.name)
            if not m or m["v"] != s.version:
                continue
            fmt = m["fmt"]
            asc = d / f"{f.name}.asc"
            installers.append(
                Installer(
                    os=_OS[fmt],  # type: ignore[arg-type]
                    arch=m["arch"],  # type: ignore[arg-type]
                    format=fmt,  # type: ignore[arg-type]
                    file_name=f.name,
                    size_bytes=f.stat().st_size,
                    sha256=sums.get(f.name, ""),
                    url=_signed_url(s.version, f.name, now),
                    signature_url=_signed_url(s.version, asc.name, now) if asc.is_file() else None,
                )
            )
    return Downloads(
        version=s.version,
        installers=installers,
        gpg_fingerprint=fingerprint,
        gpg_public_key_url=f"{s.origin}/updates/{s.version}/keyconnect-gpg.asc",
        sha256sums_url=f"{s.origin}/updates/{s.version}/SHA256SUMS",
    )
