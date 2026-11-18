"""Public config, hardening headers, CORS and the web client's history-path fallback (L1).

Scenarios from tasks 10.5, 10.8, 10.12, 10.36 (L1 halves).
"""

import pytest
from fastapi.testclient import TestClient
from keyconnect_api.app import create_app

CSP_PARTS = ("script-src 'self'", "style-src 'self'", "frame-ancestors 'none'")


@pytest.fixture
def web_dist(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>KeyConnect</title>")
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "app.js").write_text("export {}")
    return tmp_path


@pytest.fixture
def api(web_dist, monkeypatch):
    monkeypatch.setenv("KEYCONNECT_DOMAIN", "kc.test")
    monkeypatch.setenv("KEYCONNECT_MIN_APP_VERSION", "1.2.0")
    return TestClient(create_app(web_dist=str(web_dist)), base_url="https://kc.test")


def test_public_config_before_sign_in(api):
    """E369 (10.12): issuer, client ids, minAppVersion, API version, flags; nothing secret."""
    r = api.get("/api/public/config")
    assert r.status_code == 200
    cfg = r.json()
    assert cfg["issuer"] == "https://kc.test/auth/realms/keyconnect"
    assert (cfg["web_client_id"], cfg["desktop_client_id"]) == ("kc-web", "kc-desktop")
    assert cfg["min_app_version"] == "1.2.0" and cfg["api_version"] == "1.0" and cfg["features"]
    assert cfg["update_manifest_url"] == "https://kc.test/updates/latest.json"
    assert not [k for k in cfg if "secret" in k.lower()]
    assert api.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize(
    "path,status",
    [("/healthz", 200), ("/api/web/me", 401), ("/nope.css", 404), ("/api/public/config", 200), ("/metrics/cost", 200)],
)
def test_hardening_headers_on_every_response(api, path, status):
    """E393 (10.36): CSP (no inline script), HSTS without preload, nosniff, no-referrer on 200/401/404."""
    r = api.get(path)
    assert r.status_code == status
    csp = r.headers["content-security-policy"]
    assert all(p in csp for p in CSP_PARTS) and "unsafe-inline" not in csp
    assert "preload" not in r.headers["strict-transport-security"]
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-keyconnect-api"] == "1.0"


def test_operator_enables_hsts_preload(web_dist, monkeypatch):
    monkeypatch.setenv("KEYCONNECT_HSTS_PRELOAD", "true")
    r = TestClient(create_app(web_dist=str(web_dist))).get("/healthz")
    assert r.headers["strict-transport-security"].endswith("; preload")


def test_cors_allows_only_the_own_origin(api):
    """E365 (10.8): evil and null origins get no Access-Control-Allow-Origin; the own origin does."""
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-csrf-token"}
    for origin in ("https://evil.example", "null"):
        r = api.options("/api/web/keys", headers={"Origin": origin, **pre})
        assert "access-control-allow-origin" not in r.headers
        r = api.get("/api/web/me", headers={"Origin": origin})
        assert "access-control-allow-origin" not in r.headers
    r = api.options("/api/web/keys", headers={"Origin": "https://kc.test", **pre})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "https://kc.test"


@pytest.mark.parametrize(
    "path", ["/metrics", "/metrics/cost", "/metrics/people", "/api-access", "/download", "/apiv2", "/no-such-page"]
)
def test_page_paths_serve_the_web_client(api, path):
    """E362 (10.5): page paths (incl. `/apiv2`) get index.html, never 401 JSON; the client handles sign-in."""
    r = api.get(path, follow_redirects=False)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")


@pytest.mark.parametrize(
    "path", ["/api/web/nope", "/api/events", "/v1/nope", "/internal/nope", "/updates", "/js/missing.js", "/auth/x"]
)
def test_api_and_asset_paths_never_fall_back(api, path):
    assert api.get(path).status_code in (401, 404)


def test_old_api_page_redirects(api):
    r = api.get("/api", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/api-access"
    assert api.get("/js/app.js").text == "export {}"
