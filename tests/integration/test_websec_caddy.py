"""L2 Caddy route classes and admin hosts (web-security, litellm-admin): internal paths, encoded slashes,
LiteLLM management paths, `/auth/admin`, forward_auth on the admin hosts, query-free access logs.

Tasks 5.7, 5.69, 5.72 (main-host half), 10.11, 10.16, 10.17, 10.42 (Caddy half).
"""

import http.client
import subprocess
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from kcstack import COMPOSE, PROXY, ROOT

U = urlsplit(PROXY)
DOMAIN, PORT = U.hostname, U.port or 80
GW, KA = f"gateway.{DOMAIN}", f"kcadmin.{DOMAIN}"


def raw(method: str, target: str, host: str | None = None, headers: dict | None = None) -> http.client.HTTPResponse:
    """Sends the request target byte for byte (no client-side path cleaning or re-encoding)."""
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=15)
    c.putrequest(method, target, skip_host=True)
    c.putheader("Host", f"{host or DOMAIN}:{PORT}")
    for k, v in (headers or {}).items():
        c.putheader(k, v)
    c.endheaders()
    r = c.getresponse()
    r.read()
    c.close()
    return r


@pytest.mark.parametrize("host", [None, GW, KA])
def test_internal_paths_are_404_on_every_host(stack, host):
    """E373 (10.16), X127 (5.69)."""
    for target in ("/internal/authz", "/internal/keycloak-events", "/internal/model-cost-map.json"):
        assert raw("GET", target, host).status == 404, (host, target)
    assert raw("GET", "/api/../internal/authz").status == 404


def test_encoded_slashes_only_in_model_ids(stack):
    """E368 (10.11)."""
    assert raw("GET", "/api/web/accounts%2fx").status == 400
    assert raw("GET", "/api/web/accounts%2Fx").status == 400
    assert raw("POST", "/v1/responses%2F..").status == 400
    assert raw("GET", "/v1/models/anthropic%2Fclaude-sonnet-4-5").status == 401  # reaches keyconnect-api (no key)


def test_keycloak_admin_blocked_and_v1_segment_exact(stack):
    """E195 (5.7): `/auth/admin*` blocked on the main host; `/v1x/responses` is not a model route."""
    for target in ("/auth/admin", "/auth/admin/master/console/", "/auth/admin/realms/keyconnect/users"):
        assert raw("GET", target).status == 404
    r = raw("POST", "/v1x/responses", headers={"Content-Length": "0"})
    assert r.status in (404, 405) and r.getheader("x-keyconnect-api")  # keyconnect-api answered, not LiteLLM


@pytest.mark.parametrize(
    "path",
    [
        "/key/generate",
        "/model/new",
        "/team/new",
        "/user/new",
        "/reload/model_cost_map",
        "/config/update",
        "/global/spend",
        "/spend/logs",
        "/ui/",
        "/login",
        "/sso/key/generate",
    ],
)
def test_litellm_management_paths_blocked_on_main_host(stack, master_key, path):
    """X130 (5.72), main-host half: blocked even with the master key."""
    r = httpx.post(f"{PROXY}{path}", headers={"Authorization": f"Bearer {master_key}"}, json={})
    assert r.status_code == 404
    assert "litellm" not in r.text.lower()


@pytest.mark.parametrize("host,target", [(GW, "/ui/"), (KA, "/auth/admin/keyconnect/console/")])
def test_admin_hosts_redirect_to_the_gate_sign_in(stack, host, target):
    """E374 (10.17): no admin session -> the gate sign-in, never the admin site."""
    r = raw("GET", target, host)
    assert r.status == 302
    loc = r.getheader("location")
    assert loc.startswith(f"http://{host}:{PORT}/api/web/auth/gate/login?rd=")
    start = raw("GET", urlsplit(loc).path + "?" + urlsplit(loc).query, host)
    assert start.status == 302
    q = {k: v[0] for k, v in parse_qs(urlsplit(start.getheader("location")).query).items()}
    assert q["client_id"] == "kc-gate" and q["acr_values"] == "mfa" and q["max_age"] == "43200"
    assert q["redirect_uri"] == f"http://{host}:{PORT}/api/web/auth/gate/callback"


def test_admin_host_forged_user_header_and_cookie_get_no_access(stack):
    r = raw("GET", "/ui/", GW, {"X-KeyConnect-User": "admin", "Cookie": "__Host-kc-gate=forged"})
    assert r.status == 302


def test_access_log_has_no_query_strings(stack):
    marker = f"kc-canary-{uuid.uuid4().hex[:8]}"
    httpx.get(f"{PROXY}/api/web/auth/callback", params={"code": marker, "state": marker})
    httpx.get(f"{PROXY}/healthz", headers={"Authorization": f"Bearer {marker}"})
    logs = subprocess.run(
        [*COMPOSE, "logs", "proxy", "keyconnect-api", "--since", "2m"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "/api/web/auth/callback" in logs
    assert marker not in logs
