"""WP-web L2: the web client as served by the real stack (static assets, old path, sign-in gate).
Parts that need a browser session or a route still answering 501 skip until that route lands."""

import re
from urllib.parse import urljoin

import httpx
import pytest
from kcstack import PROXY

SEEDED = ("ana@example.com", "platform")


def _referenced_assets(index: str) -> list[str]:
    return re.findall(r'(?:src|href)="(/[^"]+)"', index)


def test_e402_static_assets_are_public_and_carry_no_data(stack):
    index = httpx.get(f"{PROXY}/")
    assert index.status_code == 200
    assets = _referenced_assets(index.text)
    assert "/js/app.js" in assets
    css = [a for a in assets if a.endswith(".css")]
    fonts = set()
    for path in assets:
        r = httpx.get(f"{PROXY}{path}")
        assert r.status_code == 200, path
        for word in SEEDED:
            # a whole word: `qwen_ai_platform` is a provider id, not our group
            assert not re.search(rf"(?<![\w@.]){re.escape(word)}\b", r.text), (path, word)
        if path in css:
            found = re.findall(r"url\(['\"]?([^)'\"]+\.woff2)", r.text)
            fonts.update(urljoin(path, f) for f in found)  # relative to the root-absolute stylesheet
    assert fonts
    for font in fonts:
        assert httpx.get(f"{PROXY}{font}").status_code == 200, font


def test_e402_me_without_session_is_401_without_user_data(stack):
    r = httpx.get(f"{PROXY}/api/web/me")
    if r.status_code == 501:
        pytest.skip("GET /api/web/me is still the wave-0 stub (WP-websec)")
    assert r.status_code == 401
    for word in SEEDED:
        assert word not in r.text


def test_e405_old_api_path_redirects(stack):
    for path in ("/api", "/api?x=1"):
        r = httpx.get(f"{PROXY}{path}", follow_redirects=False)
        assert r.status_code == 301, path
        assert r.headers["location"] == "/api-access"
    assert httpx.get(f"{PROXY}/api/web/me", follow_redirects=False).status_code != 301
