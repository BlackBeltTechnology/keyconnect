"""L2 web-security for update files and installers through Caddy (tasks 10.13, 10.14, 10.47).

Reuses WP-release's `release` fixture (fixture files in the slot's `downloads` volume under version `dev`)."""

from urllib.parse import urlsplit

import httpx
from kcstack import PROXY
from test_release_downloads import V, release  # noqa: F401 (fixture)
from test_websec_bff import Browser, admin, group, user  # noqa: F401 (fixtures)

SETUP = f"KeyConnect-Setup-{V}-x64.exe"


def _signed(b: Browser, file_name: str) -> str:
    body = b.get("/api/web/downloads").json()
    u = urlsplit(next(i for i in body["installers"] if i["file_name"] == file_name)["url"])
    return f"{u.path}?{u.query}"


def _signed_in(user) -> Browser:  # noqa: F811
    b = Browser()
    b.sign_in(user["username"], user["password"])
    return b


def test_manifest_ignores_a_foreign_host(release):  # noqa: F811
    """E370 (10.13): `Host: evil.example` (and a forwarded host) to the server: the manifest's URLs all stay on the
    configured domain, or the request is refused."""
    host = urlsplit(PROXY).netloc
    for headers in ({"Host": "evil.example"}, {"Host": host, "X-Forwarded-Host": "evil.example"}):
        r = httpx.get(f"{PROXY}/updates/latest.json", headers=headers)
        if r.status_code != 200 or not r.content:
            continue  # refused (Caddy answers an unknown host with an empty body)
        assert "evil.example" not in r.text, headers
        urls = [p["url"] for p in r.json()["platforms"].values()]
        assert urls and all(u.startswith(f"{PROXY}/updates/{V}/") for u in urls), urls


def test_signature_does_not_carry_to_another_file(release, user):  # noqa: F811
    """E371 (10.14): a valid signed URL for the Setup.exe with the path changed to the AppImage, same signature and
    expiry: 403, 0 bytes of either file."""
    b = _signed_in(user)
    url = _signed(b, SETUP)
    assert SETUP in url
    r = b.get(url.replace(SETUP, f"KeyConnect-{V}-x64.AppImage"))
    assert r.status_code == 403
    assert SETUP.encode() not in r.content and f"KeyConnect-{V}-x64.AppImage".encode() not in r.content


def test_installer_url_lives_five_minutes(release, user, clock):  # noqa: F811
    """E3005 (10.47): signed at t0, opened with the session at t0+4:40 (200, the installer) and t0+5:10 (401/403,
    no installer bytes)."""
    b = _signed_in(user)
    url = _signed(b, SETUP)
    clock.advance(4 * 60 + 40)  # room for a slow machine: real time goes on too
    r = b.get(url)
    assert r.status_code == 200 and r.content == SETUP.encode()
    clock.advance(30)
    r = b.get(url)
    assert r.status_code in (401, 403) and SETUP.encode() not in r.content
