"""Brand icons of the web client are public static files with image/manifest types (L1).

The dist here is `server/web/public` itself: Vite copies it 1:1 to the dist root, so these are the served names.
"""

import pathlib
import shutil

import pytest
from fastapi.testclient import TestClient
from keyconnect_api.app import create_app

PUBLIC = pathlib.Path(__file__).resolve().parents[5] / "server" / "web" / "public"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("KEYCONNECT_DOMAIN", "kc.test")
    dist = tmp_path / "dist"
    shutil.copytree(PUBLIC / "icons", dist / "icons")
    (dist / "index.html").write_text("<!doctype html><title>KeyConnect</title>")
    for name in ("favicon.ico", "favicon.svg", "apple-touch-icon.png", "manifest.webmanifest"):
        shutil.copy(PUBLIC / name, dist / name)
    return TestClient(create_app(web_dist=str(dist)), base_url="https://kc.test")


@pytest.mark.parametrize(
    "path,ctype",
    [
        ("/favicon.ico", "image/"),
        ("/favicon.svg", "image/svg+xml"),
        ("/apple-touch-icon.png", "image/png"),
        ("/manifest.webmanifest", "application/manifest+json"),
        ("/icons/icon-192.png", "image/png"),
        ("/icons/icon-512.png", "image/png"),
        ("/icons/maskable-512.png", "image/png"),
    ],
)
def test_icons_are_served_without_sign_in(api, path, ctype):
    r = api.get(path)
    assert r.status_code == 200 and r.headers["content-type"].startswith(ctype) and r.content


def test_manifest_icons_are_served(api):
    icons = api.get("/manifest.webmanifest").json()["icons"]
    assert any(i.get("purpose") == "maskable" for i in icons)
    for icon in icons:
        assert api.get(icon["src"]).status_code == 200, icon["src"]
