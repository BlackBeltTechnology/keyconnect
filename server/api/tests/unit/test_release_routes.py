"""L1: installers and app updates (routes/releases.py): signed 5-minute installer URLs behind a session, the public
update manifest built with this server's URLs, update files only under /updates (release-deployment)."""

import asyncio
import dataclasses
import hashlib
from pathlib import Path
from urllib.parse import unquote, urlsplit

import fakeredis
import pytest
from fastapi.testclient import TestClient
from keyconnect_api import settings as settings_mod
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, web_principal
from keyconnect_api.errors import unauthenticated
from keyconnect_api.security import runtime
from keyconnect_api.security.oidc import OIDC
from keyconnect_plugin.clock import OFFSET_KEY

V = "0.9.0"
FILES = {
    f"KeyConnect-{V}-arm64.dmg": b"dmg",
    f"KeyConnect-{V}-x64.dmg": b"dmgx64",
    f"KeyConnect-{V}-arm64.app.tar.gz": b"app",
    f"KeyConnect-{V}-arm64.app.tar.gz.sig": b"sig-macarm",
    f"KeyConnect-{V}-x64.app.tar.gz": b"appx64",
    f"KeyConnect-{V}-x64.app.tar.gz.sig": b"sig-mac64",
    f"KeyConnect-Setup-{V}-x64.exe": b"exe64",
    f"KeyConnect-Setup-{V}-x64.exe.sig": b"sig-win64",
    f"KeyConnect-Setup-{V}-arm64.exe": b"exearm",
    f"KeyConnect-Setup-{V}-arm64.exe.sig": b"sig-winarm",
    f"KeyConnect-{V}-x64-portable.zip": b"zip64",
    f"KeyConnect-{V}-arm64-portable.zip": b"ziparm",
    f"KeyConnect-{V}-x64.AppImage": b"ai64",
    f"KeyConnect-{V}-x64.AppImage.sig": b"sig-lin64",
    f"KeyConnect-{V}-x64.AppImage.asc": b"gpg",
    f"KeyConnect-{V}-arm64.AppImage": b"aiarm",
    f"KeyConnect-{V}-arm64.AppImage.sig": b"sig-linarm",
    f"KeyConnect-{V}-arm64.AppImage.asc": b"gpg",
    f"keyconnect_{V}_amd64.deb": b"deb64",
    f"keyconnect_{V}_amd64.deb.asc": b"gpg",
    f"keyconnect_{V}_arm64.deb": b"debarm",
    f"keyconnect_{V}_arm64.deb.asc": b"gpg",
    f"keyconnect-server-{V}.tar.gz": b"server",
    f"keyconnect-server-{V}.tar.gz.asc": b"gpg",
    "release-url.txt": b"https://github.com/o/r/releases/download/v0.9.0\n",
    "keyconnect-gpg.asc": b"-----BEGIN PGP PUBLIC KEY BLOCK-----",
    "gpg-fingerprint.txt": b"ABCD 1234\n",
}
DMG = f"KeyConnect-{V}-arm64.dmg"
BUNDLE = f"keyconnect-server-{V}.tar.gz"


@pytest.fixture
def env(tmp_path: Path):
    d = tmp_path / V
    d.mkdir()
    for name, data in FILES.items():
        (d / name).write_bytes(data)
    sums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {n}\n"
        for n, data in FILES.items()
        if n.lower().startswith("keyconnect-") or n.startswith("keyconnect_")
    )
    (d / "SHA256SUMS").write_text(sums)
    (tmp_path / "0.8.0").mkdir()
    (tmp_path / "0.8.0" / DMG.replace(V, "0.8.0")).write_bytes(b"old")
    s = settings_mod.load(
        {
            "KEYCONNECT_DOMAIN": "kc.test",
            "KEYCONNECT_VERSION": V,
            "KEYCONNECT_DOWNLOADS_DIR": str(tmp_path),
            "KEYCONNECT_DOWNLOAD_URL_SECRET": "dl-secret",
            "KEYCONNECT_TEST_CLOCK": "1",
            "KEYCONNECT_MIN_APP_VERSION": "1.0.0",
        }
    )
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    runtime.set_runtime(runtime.Runtime(s, redis, OIDC(s)))
    app = create_app(web_dist=str(tmp_path / "noweb"))
    signed_in = {"on": True}

    def principal() -> Principal:
        if not signed_in["on"]:
            raise unauthenticated()
        return Principal(user_id="u1", group_id="g1", group_state="one", is_admin=False, kind="web")

    app.dependency_overrides[web_principal] = principal
    client = TestClient(app, base_url="https://kc.test")

    def shift(seconds: int) -> None:
        asyncio.run(redis.set(OFFSET_KEY, seconds * 1000))

    yield client, signed_in, shift
    runtime.set_runtime(None)


def _path(url: str) -> str:
    u = urlsplit(url)
    return f"{u.path}?{u.query}"


def test_downloads_lists_the_ten_installers_with_signed_urls(env):
    client, _, _ = env
    body = client.get("/api/web/downloads").json()
    assert body["version"] == V
    kinds = sorted((i["os"], i["arch"], i["format"]) for i in body["installers"])
    assert kinds == sorted(
        [("macos", a, "dmg") for a in ("x64", "arm64")]
        + [("windows", a, f) for a in ("x64", "arm64") for f in ("exe", "zip")]
        + [("linux", a, f) for a in ("x64", "arm64") for f in ("AppImage", "deb")]
    )
    dmg = next(i for i in body["installers"] if i["format"] == "dmg" and i["arch"] == "arm64")
    assert dmg["url"].startswith(f"https://kc.test/downloads/{V}/{DMG}?expires=") and "&sig=" in dmg["url"]
    assert dmg["size_bytes"] == 3 and len(dmg["sha256"]) == 64 and dmg["signature_url"] is None
    deb = next(i for i in body["installers"] if i["format"] == "deb" and i["arch"] == "arm64")
    assert deb["signature_url"] and f"/downloads/{V}/keyconnect_{V}_arm64.deb.asc?" in deb["signature_url"]
    assert body["gpg_fingerprint"] == "ABCD 1234"
    assert body["gpg_public_key_url"] == f"https://kc.test/updates/{V}/keyconnect-gpg.asc"
    assert body["sha256sums_url"] == f"https://kc.test/updates/{V}/SHA256SUMS"


@pytest.mark.parametrize(
    ("public_url", "tail"),
    [
        ("https://kc.test", "@kc.test"),
        ("https://KC.test:8443", "@kc.test,8443"),
        ("http://localhost:8480", ""),  # test stacks: the app takes https servers only
        ("https://[::1]:8443", ""),  # not a file name every system accepts
    ],
)
def test_installer_names_end_in_the_server_address(env, public_url, tail):
    """web-frontend "Installer names carry the server address": the configured origin (never the request's host) in the
    listed name and in Content-Disposition; URL paths, SHA256SUMS, /updates and the server bundle keep release names."""
    client, _, _ = env
    rt = runtime.get()
    rt.settings = dataclasses.replace(rt.settings, public_url=public_url)
    body = client.get("/api/web/downloads", headers={"Host": "evil.example"}).json()
    names = {i["format"] + i["arch"]: i["file_name"] for i in body["installers"]}
    assert names["dmgarm64"] == f"KeyConnect-{V}-arm64{tail}.dmg"
    assert names["exex64"] == f"KeyConnect-Setup-{V}-x64{tail}.exe"
    assert names["zipx64"] == f"KeyConnect-{V}-x64-portable{tail}.zip"
    assert names["AppImagearm64"] == f"KeyConnect-{V}-arm64{tail}.AppImage"
    assert names["debx64"] == f"keyconnect_{V}_amd64{tail}.deb"
    deb = next(i for i in body["installers"] if i["format"] == "deb" and i["arch"] == "x64")
    assert f"/downloads/{V}/keyconnect_{V}_amd64.deb?" in deb["url"]
    assert deb["sha256"] == hashlib.sha256(b"deb64").hexdigest()

    def saved(url: str) -> str:
        r = client.get(_path(url), headers={"Host": "evil.example"})
        assert r.status_code == 200
        return unquote(r.headers["content-disposition"])

    assert f"keyconnect_{V}_amd64{tail}.deb" in saved(deb["url"])
    assert f"keyconnect_{V}_amd64{tail}.deb.asc" in saved(deb["signature_url"])
    bundle = body["server"][0]
    assert bundle["file_name"] == BUNDLE and "@" not in saved(bundle["url"])
    assert "@" not in client.get(f"/updates/{V}/SHA256SUMS").text
    assert "@" not in client.get("/updates/latest.json").text


def test_downloads_lists_the_server_bundle_and_the_offline_image_sets(env):
    """release-deployment "Server release artifacts": the bundle through a signed URL (size, sha256, .asc) and the
    two image tarballs (amd64, arm64) at the GitHub release (too large for the installers image)."""
    client, _, _ = env
    server = client.get("/api/web/downloads").json()["server"]
    assert [(f["kind"], f["arch"], f["file_name"]) for f in server] == [
        ("bundle", None, BUNDLE),
        ("images", "amd64", f"keyconnect-server-images-{V}-amd64.tar.gz"),
        ("images", "arm64", f"keyconnect-server-images-{V}-arm64.tar.gz"),
    ]
    bundle, amd64, _ = server
    assert bundle["url"].startswith(f"https://kc.test/downloads/{V}/{BUNDLE}?expires=") and "&sig=" in bundle["url"]
    assert bundle["size_bytes"] == 6 and len(bundle["sha256"]) == 64
    assert f"/downloads/{V}/{BUNDLE}.asc?" in bundle["signature_url"]
    assert "install" not in bundle
    base = "https://github.com/o/r/releases/download/v0.9.0"
    assert amd64["url"] == f"{base}/keyconnect-server-images-{V}-amd64.tar.gz"
    assert amd64["signature_url"] == f"{amd64['url']}.asc"
    assert amd64["size_bytes"] is None and amd64["sha256"] == ""
    assert client.get(_path(bundle["url"])).content == b"server"


def test_server_files_only_when_the_release_has_them(env, tmp_path):
    client, _, _ = env
    (tmp_path / V / "release-url.txt").unlink()
    assert [f["kind"] for f in client.get("/api/web/downloads").json()["server"]] == ["bundle"]
    (tmp_path / V / BUNDLE).unlink()
    assert client.get("/api/web/downloads").json()["server"] == []


def test_signed_url_lifetime_and_session(env):
    client, signed_in, shift = env
    url = _path(next(i for i in client.get("/api/web/downloads").json()["installers"] if i["format"] == "dmg")["url"])
    shift(4 * 60 + 59)
    r = client.get(url)
    assert r.status_code == 200 and r.content == b"dmg"
    shift(5 * 60 + 1)
    assert client.get(url).status_code in (401, 403)
    shift(60)
    signed_in["on"] = False
    assert client.get(url).status_code in (401, 403)


def test_tampered_signed_urls_refused(env):
    client, _, _ = env
    url = _path(next(i for i in client.get("/api/web/downloads").json()["installers"] if i["format"] == "dmg")["url"])
    path, query = url.split("?")
    expires = int(query.split("expires=")[1].split("&")[0])
    variants = [
        url.replace(DMG, f"KeyConnect-Setup-{V}-x64.exe"),
        url.replace(f"/{V}/", "/0.8.0/").replace(DMG, DMG.replace(V, "0.8.0")),
        url.replace(f"expires={expires}", f"expires={expires + 3600}"),
        url.replace(f"/downloads/{V}/", f"/downloads/{V}/../0.8.0/"),  # the cleaned path names another file
        path,
    ]
    for v in variants:
        assert client.get(v).status_code in (400, 401, 403, 404, 422), v


def test_update_manifest_public_with_own_urls(env):
    client, signed_in, _ = env
    signed_in["on"] = False
    r = client.get("/updates/latest.json", headers={"X-KeyConnect-App": "0.0.1"})
    assert r.status_code == 200 and r.headers["X-KeyConnect-API"]
    m = r.json()
    assert m["version"] == V and m["pub_date"]
    assert set(m["platforms"]) == {
        "darwin-aarch64",
        "darwin-x86_64",
        "windows-x86_64",
        "windows-aarch64",
        "linux-x86_64",
        "linux-aarch64",
    }
    assert m["platforms"]["linux-aarch64"]["signature"] == "sig-linarm"
    assert m["platforms"]["darwin-x86_64"]["signature"] == "sig-mac64"
    assert m["platforms"]["windows-aarch64"]["url"] == f"https://kc.test/updates/{V}/KeyConnect-Setup-{V}-arm64.exe"
    for p in m["platforms"].values():
        assert p["url"].startswith(f"https://kc.test/updates/{V}/")
    r = client.get(urlsplit(m["platforms"]["linux-x86_64"]["url"]).path)
    assert r.status_code == 200 and r.content == b"ai64"
    assert client.get(f"/updates/{V}/KeyConnect-{V}-x64.AppImage.sig").content == b"sig-lin64"
    assert client.get(f"/updates/{V}/SHA256SUMS").status_code == 200
    assert client.get(f"/updates/{V}/{DMG}").status_code == 404  # installers only through signed URLs
    assert client.get(f"/updates/{V}/keyconnect_{V}_amd64.deb").status_code == 404
    assert client.get(f"/updates/{V}/KeyConnect-{V}-x64-portable.zip").status_code == 404
    assert client.get("/updates/0.7.0/x.AppImage").status_code == 404


def test_no_release_files_yet(env, tmp_path):
    client, _, _ = env
    s = runtime.get().settings
    runtime.get().settings = dataclasses.replace(s, version="dev")
    assert client.get("/api/web/downloads").json()["installers"] == []
    assert client.get("/updates/latest.json").status_code == 404
