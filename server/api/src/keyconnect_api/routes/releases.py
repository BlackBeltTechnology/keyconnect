"""Installers and app updates (release-deployment). WP-release.

- `/updates/latest.json`: Tauri update manifest built at runtime with this server's URLs (public, never 426).
- `/updates/<version>/<file>`: update files and their `.sig`, `SHA256SUMS`, the GPG public key (public).
- `/downloads/<version>/<file>?expires=&sig=`: installers through 5-minute signed URLs plus a session.
- `/api/web/downloads`: the installer set of the current version with fresh signed URLs (browser class), and the
  server release artifacts: `keyconnect-server-<v>.tar.gz` (signed URL) and the offline image sets
  `keyconnect-server-images-<v>-<amd64|arm64>.tar.gz` (GitHub release URL from `release-url.txt`).

Files come from `KEYCONNECT_DOWNLOADS_DIR/<version>/` (filled by `installers-init` from the keyconnect-installers
image). Names are set by the release workflow (product-prefixed, versioned, arch-tagged; arch `x64` or `arm64`):
`KeyConnect-<v>-<arch>.dmg`, `KeyConnect-Setup-<v>-<arch>.exe` (NSIS), `KeyConnect-<v>-<arch>-portable.zip`,
`KeyConnect-<v>-<arch>.AppImage`, `keyconnect_<v>_<amd64|arm64>.deb`; update files `KeyConnect-<v>-<arch>.app.tar.gz`
(macOS), the Setup.exe and the AppImage, each with `<file>.sig`; detached GPG signatures `<file>.asc` (.deb,
AppImage); `SHA256SUMS`, `keyconnect-gpg.asc`, `gpg-fingerprint.txt`.

Browsers save an installer under its release name plus this server's address (`offered_name`,
`KeyConnect-<v>-arm64@kc.example.com_8443.dmg`): the app reads it on first start (easy-first-sign-in D1).
"""

import base64
import hashlib
import hmac
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..auth import WebUser
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, forbidden
from ..security import runtime

router = APIRouter(tags=["releases"], responses=ERROR_RESPONSES)

URL_TTL_S = 300
_VER = r"(?P<v>[0-9A-Za-z.+-]+?)"
_INSTALLERS = (  # (pattern, format); arch group `a`
    (re.compile(rf"^KeyConnect-{_VER}-(?P<a>x64|arm64)\.dmg$"), "dmg"),
    (re.compile(rf"^KeyConnect-Setup-{_VER}-(?P<a>x64|arm64)\.exe$"), "exe"),
    (re.compile(rf"^KeyConnect-{_VER}-(?P<a>x64|arm64)-portable\.zip$"), "zip"),
    (re.compile(rf"^KeyConnect-{_VER}-(?P<a>x64|arm64)\.AppImage$"), "AppImage"),
    (re.compile(rf"^keyconnect_{_VER}_(?P<a>amd64|arm64)\.deb$"), "deb"),
)
_UPDATE = re.compile(
    r"^(?:KeyConnect-[0-9A-Za-z.+-]+?-(?:x64|arm64)\.(?:app\.tar\.gz|AppImage)"
    r"|KeyConnect-Setup-[0-9A-Za-z.+-]+?-(?:x64|arm64)\.exe)(?:\.sig)?$"
)
_PUBLIC_EXTRA = {"SHA256SUMS", "keyconnect-gpg.asc"}
_HOST = re.compile(r"^[0-9a-z.-]+$")
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+-]*$")
_OS = {"dmg": "macos", "exe": "windows", "zip": "windows", "AppImage": "linux", "deb": "linux"}
# Tauri v2 platform keys -> update file name for version v.
_PLATFORMS = {
    "darwin-aarch64": "KeyConnect-{v}-arm64.app.tar.gz",
    "darwin-x86_64": "KeyConnect-{v}-x64.app.tar.gz",
    "windows-x86_64": "KeyConnect-Setup-{v}-x64.exe",
    "windows-aarch64": "KeyConnect-Setup-{v}-arm64.exe",
    "linux-x86_64": "KeyConnect-{v}-x64.AppImage",
    "linux-aarch64": "KeyConnect-{v}-arm64.AppImage",
}


def _installer(name: str) -> tuple[str, str, str] | None:
    """(version, arch x64|arm64, format) of a release installer name, else None."""
    for rx, fmt in _INSTALLERS:
        if m := rx.match(name):
            return m["v"], "x64" if m["a"] == "amd64" else m["a"], fmt
    return None


def offered_name(name: str) -> str:
    """`<release name>@<host>[_<port>].<ext>` of an installer (or its .asc) from the configured public origin; the
    release name for anything else, for an http origin (test stacks) and for a host that is not a plain DNS name.
    `_` before the port: Windows forbids `:`, a `,` keeps an AppImage from starting (FUSE reads it as an option)."""
    base, asc = (name[:-4], ".asc") if name.endswith(".asc") else (name, "")
    u = urlsplit(runtime.get().settings.origin)
    if not _installer(base) or u.scheme != "https" or not _HOST.match(u.hostname or ""):
        return name
    stem, ext = base.rsplit(".", 1)
    return f"{stem}@{u.hostname}{f'_{u.port}' if u.port else ''}.{ext}{asc}"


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
    arch: Literal["x64", "arm64"]
    format: Literal["dmg", "exe", "zip", "AppImage", "deb"]
    file_name: str  # the name browsers save it under (`offered_name`)
    size_bytes: int
    sha256: str
    url: str  # signed, 5 minutes
    signature_url: str | None  # detached GPG signature (.deb, AppImage)


class ServerFile(BaseModel):
    """Server release artifacts: the bundle (deploy.sh and the deployment examples; served like an installer)
    and the offline image sets per CPU (`docker save`, attached to the GitHub release only: too large for the
    installers image, which they contain)."""

    kind: Literal["bundle", "images"]
    arch: Literal["amd64", "arm64"] | None
    file_name: str
    size_bytes: int | None  # unknown for the image sets (built after the installers image)
    sha256: str  # "" when not in this server's SHA256SUMS (image sets: the release's SHA256SUMS lists them)
    url: str
    signature_url: str | None


class Downloads(BaseModel):
    version: str
    installers: list[Installer]
    server: list[ServerFile] = []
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
    for key, pattern in _PLATFORMS.items():
        name = pattern.format(v=s.version)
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
    return FileResponse(_file(version, filename), filename=offered_name(filename))


def _server_files(d: Path, v: str, sums: dict[str, str], now: float) -> list[ServerFile]:
    """The bundle when this release has one; the image sets when the release workflow also recorded the GitHub
    release download base (`release-url.txt`)."""
    name = f"keyconnect-server-{v}.tar.gz"
    bundle = d / name
    if not bundle.is_file():
        return []
    signed = (d / f"{name}.asc").is_file()
    out = [
        ServerFile(
            kind="bundle",
            arch=None,
            file_name=name,
            size_bytes=bundle.stat().st_size,
            sha256=sums.get(name, ""),
            url=_signed_url(v, name, now),
            signature_url=_signed_url(v, f"{name}.asc", now) if signed else None,
        )
    ]
    base_file = d / "release-url.txt"
    base = base_file.read_text().strip().rstrip("/") if base_file.is_file() else ""
    if base.startswith("https://"):
        for arch in ("amd64", "arm64"):
            f = f"keyconnect-server-images-{v}-{arch}.tar.gz"
            out.append(
                ServerFile(
                    kind="images",
                    arch=arch,  # type: ignore[arg-type]
                    file_name=f,
                    size_bytes=None,
                    sha256=sums.get(f, ""),
                    url=f"{base}/{f}",
                    signature_url=f"{base}/{f}.asc" if signed else None,
                )
            )
    return out


@router.get("/api/web/downloads")
async def downloads(who: WebUser) -> Downloads:
    rt = runtime.get()
    s = rt.settings
    now = await rt.now()
    d = _release_dir(s.version)
    installers: list[Installer] = []
    server: list[ServerFile] = []
    fingerprint = ""
    if d is not None:
        sums = _sums(d)
        fp = d / "gpg-fingerprint.txt"
        fingerprint = fp.read_text().strip() if fp.is_file() else ""
        for f in sorted(d.iterdir()):
            m = _installer(f.name)
            if not m or m[0] != s.version:
                continue
            _, arch, fmt = m
            asc = d / f"{f.name}.asc"
            installers.append(
                Installer(
                    os=_OS[fmt],  # type: ignore[arg-type]
                    arch=arch,  # type: ignore[arg-type]
                    format=fmt,  # type: ignore[arg-type]
                    file_name=offered_name(f.name),
                    size_bytes=f.stat().st_size,
                    sha256=sums.get(f.name, ""),
                    url=_signed_url(s.version, f.name, now),
                    signature_url=_signed_url(s.version, asc.name, now) if asc.is_file() else None,
                )
            )
        server = _server_files(d, s.version, sums, now)
    return Downloads(
        version=s.version,
        installers=installers,
        server=server,
        gpg_fingerprint=fingerprint,
        gpg_public_key_url=f"{s.origin}/updates/{s.version}/keyconnect-gpg.asc",
        sha256sums_url=f"{s.origin}/updates/{s.version}/SHA256SUMS",
    )
