"""L2 stack-level web security: model routes on the main host (Caddy allowlist, LiteLLM never sees the refused
ones), published ports, the realm's fixed session values.

Tasks 10.10 (E367), 10.22 (E379), 10.27 (E384).
"""

import json
import subprocess
import time

import httpx
import pytest
from kcstack import COMPOSE, KEYCLOAK_ADMIN, PROXY, ROOT


def logs(since: float, *services: str) -> str:
    out = subprocess.run(
        [*COMPOSE, "logs", "--no-color", "--since", str(int(since)), *services],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    return out.stdout + out.stderr


def test_model_routes_outside_the_allowlist_never_reach_litellm(kc):
    """E367: wrong method or a non-model path under the main host is 404 at Caddy; count_tokens is keyconnect-api's."""
    key = kc.key(kc.user("modelroutes", "g"))
    auth = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    time.sleep(1.1)  # the fixture's own /key/generate on LiteLLM's port is outside the window
    since = time.time()
    calls = [
        ("GET", "/v1/responses", 404),
        ("POST", "/v1/models", 404),
        ("PUT", "/v1/chat/completions", 404),
        ("POST", "/key/generate", 404),
    ]
    for method, path, status in calls:
        r = httpx.request(method, f"{PROXY}{path}", headers=auth, content=b"{}", timeout=15)
        assert r.status_code == status, (method, path, r.text)
    r = httpx.post(
        f"{PROXY}/v1/messages/count_tokens",
        headers=auth,
        json={"model": kc.model, "messages": [{"role": "user", "content": "hi"}]},
        timeout=15,
    )
    assert r.headers.get("x-keyconnect-api"), (r.status_code, r.headers, r.text)  # answered by keyconnect-api
    time.sleep(1)
    seen = logs(since, "litellm", "litellm-b")
    for method, path, _ in calls:
        assert f'"{method} {path}' not in seen and f"{method} {path} " not in seen
    assert "count_tokens" not in seen


def test_only_the_proxy_publishes_ports():
    """E379: in the deployment compose file only Caddy publishes, on 80/443; no 4000, 8080, 9000, 5432, 6379."""
    out = subprocess.run(
        ["docker", "compose", "-f", str(ROOT / "ops/compose.yaml"), "config", "--format", "json"],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    services = json.loads(out.stdout)["services"]
    published = {name: s["ports"] for name, s in services.items() if s.get("ports")}
    assert set(published) == {"proxy"}, published
    targets = {int(p["target"]) for p in published["proxy"]}
    assert targets <= {80, 443}, targets
    assert not {4000, 8080, 9000, 5432, 6379} & {int(p.get("published") or 0) for p in published["proxy"]}


@pytest.fixture(scope="module")
def realm(stack) -> dict:
    tok = httpx.post(
        f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": stack.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
            "password": stack["KC_BOOTSTRAP_ADMIN_PASSWORD"],
        },
    )
    tok.raise_for_status()
    r = httpx.get(
        f"{KEYCLOAK_ADMIN}/admin/realms/keyconnect", headers={"Authorization": f"Bearer {tok.json()['access_token']}"}
    )
    r.raise_for_status()
    return r.json()


def test_realm_session_values_are_fixed(realm):
    """E384."""
    assert realm["accessTokenLifespan"] == 300
    assert realm["ssoSessionIdleTimeout"] == 28800
    assert realm["ssoSessionMaxLifespan"] == 2592000
    assert realm["ssoSessionIdleTimeoutRememberMe"] == 2592000
    assert realm["ssoSessionMaxLifespanRememberMe"] == 2592000
    assert realm["revokeRefreshToken"] is True
    assert realm["refreshTokenMaxReuse"] == 0
