"""L2 probes of the edge module's Caddyfile (docs/deploy/examples/_shared/modules/edge-caddy) in a throwaway
`caddy` container whose upstreams do not exist (security review
14.2): every proxied request fails with 502, so Caddy writes its `http.log.error` line next to the access line.

M1: neither log carries a query string or any key header LiteLLM accepts (Authorization, x-api-key,
x-goog-api-key, API-Key, x-litellm-api-key, Ocp-Apim-Subscription-Key) or a cookie.
M2: bodies over the route's cap get 413 from Caddy before any upstream is dialled (32 MB inference and
count_tokens, 1 MB everything else that goes to keyconnect-api). Big bodies are generated in memory, never on disk.
"""

import shutil
import socket
import subprocess
import time
import uuid

import httpx
import kc_test_containers as kct
import pytest
from kcstack import ROOT

IMAGE = "caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"  # = compose proxy
HOST = "kc.test"
MB = 1024 * 1024
# 502 = the upstream was dialled and failed; 503 = inference upstreams marked down by the active readiness health
# check (WP-gateway 3.95), Caddy answers itself. Either way the request passed Caddy's own checks.
UPSTREAM_FAILED = (502, 503)

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs docker")


EDGE = ROOT / "docs/deploy/examples/_shared/modules/edge-caddy"  # the edge module's Caddyfile, as deployed
# upstreams that do not exist on the probe's network: every proxied request fails with 502
UPSTREAMS = [
    a
    for k, v in {
        "KEYCONNECT_API_UPSTREAM": "keyconnect-api:8000",
        "KEYCONNECT_LITELLM_UPSTREAMS": "litellm:4000",
        "KEYCONNECT_LITELLM_ADMIN_UPSTREAM": "litellm:4000",
        "KEYCONNECT_KEYCLOAK_UPSTREAM": "keycloak:8080",
    }.items()
    for a in ("-e", f"{k}={v}")
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def caddy():
    port, name = _free_port(), f"kc-caddy-probe-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            "docker", "run", "--rm", "-d", *kct.owned(), "--name", name, "-p", f"127.0.0.1:{port}:80",
            "-e", f"KC_SITE_MAIN=http://{HOST}", "-e", f"KC_SITE_LITELLM_ADMIN=http://gateway.{HOST}",
            "-e", f"KC_SITE_KC_ADMIN=http://kcadmin.{HOST}", *UPSTREAMS,
            "-v", f"{EDGE}/Caddyfile:/etc/caddy/Caddyfile:ro",
            "-v", f"{ROOT}/docs/deploy/examples/_shared/caddy/keyconnect.caddy:/etc/caddy/keyconnect.caddy:ro", IMAGE,
        ],
        check=True,
        capture_output=True,
    )  # fmt: skip
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                httpx.get(f"{base}/healthz", headers={"Host": HOST}, timeout=2)
                break
            except httpx.TransportError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.3)

        def logs() -> str:
            r = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=True)
            return r.stdout + r.stderr

        yield base, logs
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


KEY_HEADERS = (
    "Authorization",
    "x-api-key",
    "x-goog-api-key",
    "API-Key",
    "x-litellm-api-key",
    "Ocp-Apim-Subscription-Key",
    "Proxy-Authorization",
    "Cookie",
    "X-Keyconnect-Signature",
)


def test_access_and_error_logs_carry_no_key_header_or_query(caddy):
    """M1: upstream failure (502) writes `http.log.error`; neither it nor the access line leaks a secret."""
    base, logs = caddy
    secrets = {h: f"sk-kc-LEAK{i}-{uuid.uuid4().hex}" for i, h in enumerate(KEY_HEADERS)}
    query = f"QLEAK-{uuid.uuid4().hex}"
    headers = {"Host": HOST} | {
        h: (f"Bearer {v}" if h == "Authorization" else f"c={v}" if h == "Cookie" else v) for h, v in secrets.items()
    }
    for method, path in (
        ("POST", "/v1/messages"),
        ("POST", "/v1/messages/count_tokens"),
        ("GET", "/v1/models"),
        ("GET", "/api/web/auth/callback"),
        ("GET", "/auth/realms/keyconnect/protocol/openid-connect/auth"),
    ):
        r = httpx.request(method, f"{base}{path}?key={query}&code={query}", headers=headers, timeout=10)
        assert r.status_code in UPSTREAM_FAILED, (path, r.status_code)
    time.sleep(0.5)
    text = logs()
    assert "http.log.error" in text and "/v1/messages" in text  # both loggers ran
    leaks = [name for name, v in (*secrets.items(), ("query", query)) if v in text]
    assert not leaks, leaks


def _body(size: int):
    chunk = b"x" * MB
    for _ in range(size // MB):
        yield chunk
    yield b"x" * (size % MB)


@pytest.mark.parametrize(
    "path,cap",
    [
        ("/v1/messages", 32 * MB),
        ("/v1/chat/completions", 32 * MB),
        ("/v1/responses", 32 * MB),
        ("/v1/messages/count_tokens", 32 * MB),
        ("/api/web/keys", MB),
        ("/api/app/accounts", MB),
        ("/api/keycloak/backchannel-logout", MB),
    ],
)
def test_bodies_over_the_route_cap_get_413_before_the_upstream(caddy, path, cap):
    """M2: within the cap the request is proxied (502: no upstream here); a declared length over the cap gets 413
    from Caddy itself (no upstream dialled). Chunked bodies: `test_websec_caddy.py` (needs a reading upstream)."""
    base, _ = caddy
    h = {"Host": HOST, "Content-Type": "application/json"}
    assert httpx.post(f"{base}{path}", headers=h, content=b"{}", timeout=30).status_code in UPSTREAM_FAILED
    big = cap + MB
    r = httpx.post(f"{base}{path}", headers=h | {"Content-Length": str(big)}, content=_body(big), timeout=60)
    assert r.status_code == 413, (path, r.status_code)
