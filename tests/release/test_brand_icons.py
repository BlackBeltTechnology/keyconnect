"""Brand icons from `assets/brand/generate.sh` are in place: Keycloak and LiteLLM favicons, LiteLLM logos, and the
desktop app icons are the KeyConnect key, not the old single-colour placeholder. Stdlib PNG decoding only."""

import pathlib
import struct
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
ICONS = ROOT / "client/src-tauri/icons"
BRAND = (0x97, 0x4D, 0x0C)  # light --accent, hsl(28 85% 32%)


def pixels(path: pathlib.Path) -> list[tuple[int, int, int, int]]:
    """RGBA pixels of an 8-bit RGB/RGBA PNG."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    pos, idat = 8, b""
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + n]
        if kind == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    assert depth == 8 and ctype in (2, 6), f"{path}: unsupported PNG type"
    bpp = 4 if ctype == 6 else 3
    raw, stride, prev, out = zlib.decompress(idat), w * bpp, bytearray(w * bpp), []
    for y in range(h):
        f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += [tuple(line[i : i + bpp]) + ((255,) if bpp == 3 else ()) for i in range(0, stride, bpp)]
        prev = line
    return out


def is_ico(path: pathlib.Path) -> bool:
    d = path.read_bytes()
    return d[:4] == b"\x00\x00\x01\x00" and struct.unpack("<H", d[4:6])[0] >= 1


def test_keycloak_theme_favicon_exists():
    assert is_ico(ROOT / "ops/keycloak/theme/keyconnect/login/resources/img/favicon.ico")


def test_litellm_admin_branding_exists():
    assert is_ico(ROOT / "ops/brand/favicon.ico")
    for name in ("logo-light.png", "logo-dark.png"):
        assert len(set(pixels(ROOT / "ops/brand" / name))) > 2, name


@pytest.mark.parametrize("name", ["32x32.png", "128x128.png", "128x128@2x.png", "icon.png", "tray-32.png"])
def test_tauri_icons_are_the_key_not_the_placeholder(name):
    px = pixels(ICONS / name)
    opaque = {p[:3] for p in px if p[3] == 255}
    assert len(opaque) > 2, f"{name} is a single-colour image"
    assert BRAND in opaque and (255, 255, 255) in opaque, name


@pytest.mark.parametrize("name", ["tray-template.png", "tray-template@2x.png"])
def test_tray_template_is_monochrome(name):
    """macOS template image: black + alpha only, with a visible glyph."""
    px = pixels(ICONS / name)
    assert {p[:3] for p in px if p[3]} == {(0, 0, 0)}
    assert any(p[3] == 255 for p in px) and any(p[3] == 0 for p in px)


def test_tauri_ico_and_icns_present():
    assert is_ico(ICONS / "icon.ico")
    assert (ICONS / "icon.icns").read_bytes()[:4] == b"icns"
