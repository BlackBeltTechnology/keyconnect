"""L2 Caddy behaviour beyond the edge route contract (web-security, litellm-admin): the admin hosts' gate sign-in
redirect, query-free access logs of the edge and keyconnect-api, count_tokens refused before its body is read.

Internal paths, encoded slashes, LiteLLM management paths, `/auth/admin`, the exact `/v1` segment, forged gate
headers and body caps are contract rules: `test_edge_contract.py` runs them through `kcdeploy.verify`
(modular-server-deployment 5.6), the same code as `deploy.sh verify`.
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
GW = f"gateway.{DOMAIN}"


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


@pytest.mark.parametrize("host,target", [(GW, "/ui/")])
def test_admin_hosts_redirect_to_the_gate_sign_in(stack, host, target):
    """E374 (10.17): no admin session -> the gate sign-in, never the admin site. A browser the gate does not know is
    asked for one check first (8.3); the second one is asked in the callback, for realm admins only."""
    r = raw("GET", target, host)
    assert r.status == 302
    loc = r.getheader("location")
    assert loc.startswith(f"http://{host}:{PORT}/api/web/auth/gate/login?rd=")
    start = raw("GET", urlsplit(loc).path + "?" + urlsplit(loc).query, host)
    assert start.status == 302
    q = {k: v[0] for k, v in parse_qs(urlsplit(start.getheader("location")).query).items()}
    assert q["client_id"] == "kc-gate" and q["acr_values"] == "pwd" and q["max_age"] == "43200"
    assert q["redirect_uri"] == f"http://{host}:{PORT}/api/web/auth/gate/callback"


def test_no_keycloak_admin_host(stack):
    """keyconnect-owns-membership 3.4: `kcadmin.<domain>` has no site (no gate redirect, no Keycloak console);
    `/auth/admin` stays blocked on the main host."""
    r = raw("GET", "/auth/admin/keyconnect/console/", f"kcadmin.{DOMAIN}")
    assert r.status != 302 and r.getheader("content-type", "") != "text/html;charset=utf-8", r.status
    assert raw("GET", "/auth/admin/keyconnect/console/", DOMAIN).status == 404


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


def _chunks(size: int):
    for _ in range(size // (1024 * 1024)):
        yield b"x" * (1024 * 1024)


def test_count_tokens_without_a_key_is_401_before_the_body(stack):
    """Security review 14.2 M2: no key -> 401 even for a body that is not JSON (it is never read)."""
    r = httpx.post(f"{PROXY}/v1/messages/count_tokens", content=b"{not json", timeout=30)
    assert r.status_code == 401, r.text
    r = httpx.post(f"{PROXY}/v1/messages/count_tokens", content=_chunks(40 * 1024 * 1024), timeout=60)
    assert r.status_code in (401, 413), r.status_code
