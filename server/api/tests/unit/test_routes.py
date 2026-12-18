"""HTTP surface contract: every spec'd endpoint exists in exactly one route class, stubs answer 501 with the
keyconnect error envelope, and the committed openapi.json matches the app."""

import json
import pathlib
import re

import pytest
from fastapi.testclient import TestClient
from keyconnect_api import openapi
from keyconnect_api.app import create_app

EXPECTED = {
    # public
    ("GET", "/healthz"),
    ("GET", "/api/public/config"),
    ("GET", "/api/public/stream-check"),
    ("GET", "/updates/latest.json"),
    ("GET", "/updates/{version}/{filename}"),
    ("POST", "/api/device/start"),  # device sign-in for tools (group-admins-and-admin-plugin 9.6)
    ("POST", "/api/device/poll"),
    # signed-URL downloads
    ("GET", "/downloads/{version}/{filename}"),
    # OIDC login + logout token
    ("GET", "/api/web/auth/login"),
    ("GET", "/api/web/auth/callback"),
    ("POST", "/api/web/auth/logout"),
    ("GET", "/api/web/auth/gate/login"),
    ("GET", "/api/web/auth/gate/callback"),
    ("POST", "/api/keycloak/backchannel-logout"),
    # browser (BFF)
    ("GET", "/api/web/me"),
    ("GET", "/api/web/devices"),
    ("DELETE", "/api/web/devices/{device_id}"),
    ("GET", "/api/web/access"),
    ("GET", "/api/web/keys"),
    ("POST", "/api/web/keys"),
    ("DELETE", "/api/web/keys/{key_id}"),
    ("GET", "/api/web/accounts"),
    ("GET", "/api/web/accounts/{account_id}"),
    ("GET", "/api/web/downloads"),
    ("GET", "/api/web/kpi/overview"),
    ("GET", "/api/web/kpi/cost"),
    ("GET", "/api/web/kpi/performance"),
    ("GET", "/api/web/kpi/reliability"),
    ("GET", "/api/web/kpi/accounts"),
    ("GET", "/api/web/kpi/people"),
    ("GET", "/api/web/kpi/model-insight"),
    ("POST", "/api/web/device/lookup"),
    ("POST", "/api/web/device/approve"),
    ("POST", "/api/web/device/deny"),
    # browser: group admins (group-admins-and-admin-plugin 4.5)
    ("GET", "/api/web/group"),
    ("PUT", "/api/web/group/settings"),
    ("GET", "/api/web/group/preview-options"),
    ("POST", "/api/web/group/preview"),
    ("GET", "/api/web/group/members"),
    ("POST", "/api/web/group/lookup"),
    ("POST", "/api/web/group/people"),
    ("POST", "/api/web/group/invites"),
    ("DELETE", "/api/web/group/invites/{invite_id}"),
    ("DELETE", "/api/web/group/members/{user_id}"),
    ("PUT", "/api/web/group/members/{user_id}/home"),
    ("GET", "/api/web/group/sharing"),
    ("GET", "/api/web/group/audit"),
    ("GET", "/api/web/group/accounts"),  # group accounts (task 9.10)
    ("POST", "/api/web/group/accounts"),
    ("PATCH", "/api/web/group/accounts/{account_id}"),
    ("DELETE", "/api/web/group/accounts/{account_id}"),
    ("POST", "/api/web/group/accounts/{account_id}/relogin"),
    ("GET", "/api/web/group/providers"),
    ("POST", "/api/web/group/logins"),
    ("GET", "/api/web/group/logins/{login_id}"),
    ("POST", "/api/web/group/logins/{login_id}/redirect"),
    # browser: invitations and invite links
    ("GET", "/api/web/invites"),
    ("POST", "/api/web/invites/{invite_id}/accept"),
    ("POST", "/api/web/invites/{invite_id}/decline"),
    ("GET", "/api/web/invite-links"),
    ("POST", "/api/web/invite-links"),
    ("PUT", "/api/web/invite-links/settings"),
    ("DELETE", "/api/web/invite-links/{link_id}"),
    ("GET", "/api/web/invite-links/held"),
    ("POST", "/api/web/invite-links/held/accept"),
    ("GET", "/api/web/invite-links/{token}"),
    ("POST", "/api/web/invite-links/{token}/hold"),
    ("POST", "/api/web/invite-links/{token}/accept"),
    # desktop
    ("GET", "/api/app/me"),
    ("PUT", "/api/app/me/notifications"),
    ("PUT", "/api/app/device"),
    ("POST", "/api/app/signout"),
    ("GET", "/api/app/events"),
    ("GET", "/api/app/providers"),
    ("GET", "/api/app/accounts"),
    ("POST", "/api/app/accounts"),
    ("PATCH", "/api/app/accounts/{account_id}"),
    ("DELETE", "/api/app/accounts/{account_id}"),
    ("POST", "/api/app/logins"),
    ("GET", "/api/app/logins/{login_id}"),
    ("POST", "/api/app/logins/{login_id}/redirect"),
    ("DELETE", "/api/app/logins/{login_id}"),
    ("PUT", "/api/app/accounts/{account_id}/sharing"),
    ("GET", "/api/app/gifts"),
    ("DELETE", "/api/app/gifts/{gift_id}"),
    ("GET", "/api/app/queue"),
    ("PUT", "/api/app/queue"),
    ("GET", "/api/app/group/accounts"),
    ("GET", "/api/app/asks"),
    ("POST", "/api/app/asks"),
    ("POST", "/api/app/asks/{ask_id}/answer"),
    # model (API key) routes served by keyconnect-api
    ("GET", "/v1/models"),
    ("GET", "/v1/models/{model_id}"),
    ("POST", "/v1/messages/count_tokens"),
    # internal (compose network only)
    ("GET", "/internal/authz"),
    ("GET", "/internal/model-cost-map.json"),
}

ROUTE_CLASSES = [  # (class, path regex); order = first match (web-security "Every route belongs to exactly one")
    ("oidc_login", r"^/api/web/auth/"),
    ("browser", r"^/api/web/"),
    ("desktop", r"^/api/app/"),
    ("model", r"^/v1/"),
    ("logout_token", r"^/api/keycloak/backchannel-logout$"),
    ("internal", r"^/internal/"),
    ("downloads", r"^/downloads/"),
    ("public", r"^(/healthz|/api/public/(config|stream-check)|/api/device/(start|poll)|/updates/.*)$"),
    ("plugin", r"^/kc-plugin/api/"),  # LiteLLM admin host only: gate + plugin session (admin-plugin)
]

OPEN = {("GET", "/healthz")}
# WP-websec: implemented routes without a credential dependency (own tests in test_websec_*.py)
OPEN |= {("GET", "/api/public/config"), ("GET", "/api/web/auth/login"), ("POST", "/api/keycloak/backchannel-logout")}
OPEN |= {("GET", "/api/web/auth/gate/login"), ("GET", "/api/web/auth/gate/callback"), ("GET", "/internal/authz")}
OPEN |= {("GET", "/v1/models"), ("GET", "/v1/models/{model_id}"), ("POST", "/v1/messages/count_tokens")}  # API key
OPEN |= {("GET", "/internal/model-cost-map.json")}  # WP-gateway: internal network only (Caddy 404s it)
OPEN |= {("GET", "/updates/latest.json"), ("GET", "/updates/{version}/{filename}")}  # WP-release: public
OPEN |= {("GET", "/api/public/stream-check")}  # edge stream check (fix-desktop-reconnecting)
OPEN |= {("POST", "/api/device/start"), ("POST", "/api/device/poll")}  # device sign-in (test_websec_device.py)
# join page: the anonymous link lookup and hold (generic 404 for every invalid link; tests in unit/groupadmin)
OPEN |= {("GET", "/api/web/invite-links/{token}"), ("POST", "/api/web/invite-links/{token}/hold")}
OPEN |= {("GET", "/api/web/invite-links/held")}


def _routes(app):
    return {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops}


def test_every_endpoint_exists():
    assert _routes(create_app()) >= EXPECTED


def test_every_endpoint_has_exactly_one_route_class():
    for method, path in _routes(create_app()):
        classes = [c for c, rx in ROUTE_CLASSES if re.match(rx, path)]
        assert classes, (method, path)


def _example(schema, defs):
    if "$ref" in schema:
        return _example(defs[schema["$ref"].rsplit("/", 1)[1]], defs)
    if "anyOf" in schema:
        return _example(schema["anyOf"][0], defs)
    if "enum" in schema:
        return schema["enum"][0]
    if schema.get("format") == "uuid":
        return "00000000-0000-0000-0000-000000000001"
    t = schema.get("type")
    if t == "object":
        return {
            k: _example(v, defs) for k, v in schema.get("properties", {}).items() if k in schema.get("required", [])
        }
    if t == "array":
        return []
    return {"string": "x", "integer": schema.get("minimum", 5), "number": 5, "boolean": False}.get(t, "x")


@pytest.mark.parametrize("method,path", sorted(EXPECTED - OPEN))
def test_stub_answers_501_with_envelope(method, path):
    app = create_app()
    spec = app.openapi()
    op = spec["paths"][path][method.lower()]
    defs = spec.get("components", {}).get("schemas", {})
    params = {p["name"]: _example(p.get("schema", {}), defs) for p in op.get("parameters", []) if p["required"]}
    url = path
    for name in re.findall(r"{(\w+)}", path):
        url = url.replace("{" + name + "}", str(params.pop(name, "x")))
    kwargs = {"params": {k: v for k, v in params.items() if not k[0].isupper() and "-" not in k}}
    content = op.get("requestBody", {}).get("content", {})
    if "application/json" in content:
        kwargs["json"] = _example(content["application/json"]["schema"], defs)
    elif "application/x-www-form-urlencoded" in content:
        kwargs["data"] = _example(content["application/x-www-form-urlencoded"]["schema"], defs)
    response = TestClient(create_app()).request(method, url, **kwargs, follow_redirects=False)
    # routes behind a credential dependency answer 401 without one (WP-websec), stubs 501
    assert response.status_code in (401, 501), response.text
    assert response.headers["x-keyconnect-origin"] == "gateway"
    expected = "keyconnect_unauthenticated" if response.status_code == 401 else "keyconnect_not_implemented"
    assert response.json()["error"]["type"] == expected


def test_anthropic_callers_get_anthropic_error_shape():
    response = TestClient(create_app()).post(
        "/v1/messages/count_tokens", json={"model": "m", "messages": []}, headers={"anthropic-version": "2023-06-01"}
    )
    assert response.json() == {
        "type": "error",
        "error": {"type": "keyconnect_unauthenticated", "message": "This API key is not valid"},
    }


def test_old_api_path_redirects():
    response = TestClient(create_app()).get("/api?x=1", follow_redirects=False)
    assert response.status_code == 301 and response.headers["location"] == "/api-access"


def test_committed_openapi_matches_app():
    committed = pathlib.Path(openapi.OUT).read_text()
    assert json.loads(committed) == create_app().openapi(), "run: uv run python -m keyconnect_api.openapi"
    assert committed == openapi.render(create_app())


def test_openapi_schema_names_are_unique_and_short():
    """Two route modules with a model of the same name make FastAPI emit module-path names
    (keyconnect_api__routes__…__LoginStatus), and the desktop app's generated client (client/src-tauri/build.rs) loses
    the short name it imports."""
    names = list(create_app().openapi()["components"]["schemas"])
    assert [n for n in names if "__" in n] == []
