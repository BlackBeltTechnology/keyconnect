"""L2 release-deployment host routing on the running stack: `/auth/admin` variants never reach Keycloak (13.7),
encoded model ids (13.8), the main-host `/v1` routing table (13.9), management paths never reach LiteLLM
(13.10), only the proxy is published and LiteLLM is reachable from the compose network (13.14), health checks
and a status-only `/healthz` (13.47), proxy access logs without query strings or Referer (13.48).
Upstreams are counted from the containers' access logs (Keycloak's is on in the test example's overlay, path only).
"""

import json
import os
import re
import subprocess
import sys
import time
import uuid

import httpx
from kcstack import COMPOSE, PROXY, ROOT, wait_until
from test_websec_caddy import raw

LONG = {"proxy", "litellm", "keyconnect-api", "keycloak", "postgres", "redis", "redis-kc", "backup"}


def logs(since: float, *services: str) -> str:
    out = subprocess.run(
        [*COMPOSE, "logs", "--no-color", "--since", str(int(since)), *services],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    return out.stdout + out.stderr


def member(kc, models: list[str] | None = None) -> str:
    me = kc.user("me", "g")
    kc.account("A", me, "g", models=models)
    return kc.key(me)


def test_keycloak_admin_variants_never_reach_keycloak(stack):
    """E485 (13.7)."""
    since = time.time() - 1
    for target in ("/auth/admin", "/auth/admin/", "/auth/./admin/master/console/", "/auth/%61dmin/master/console/"):
        assert raw("GET", target).status == 404, target
    assert raw("GET", "/auth/realms/keyconnect/.well-known/openid-configuration").status == 200  # log is on
    assert wait_until(lambda: "/auth/realms/keyconnect/.well-known" in logs(since, "keycloak"), 10)
    seen = [line for line in logs(since, "keycloak").splitlines() if "kc-access" in line]
    # only the probed paths: keyconnect-api calls the admin API itself (/auth/admin/realms/..., inside the network)
    probed = re.compile(r"kc-access \S+ /auth/(?:\./)?(?:admin|%61dmin)(?:/|/master/console/)? \d")
    assert [line for line in seen if probed.search(line)] == []


def test_encoded_model_ids(kc):
    """E486 (13.8): lowercase `%2f` resolves the model; `..` stays inside the model route; `/api%2Fweb` refused."""
    key = member(kc, ["anthropic/claude-sonnet-4-5"])
    auth = {"Authorization": f"Bearer {key}"}
    r = raw("GET", "/v1/models/anthropic%2fclaude-sonnet-4-5", headers=auth)
    assert r.status == 200
    r = httpx.get(f"{PROXY}/v1/models/anthropic%2fclaude-sonnet-4-5", headers=auth)
    assert r.json()["id"] == "anthropic/claude-sonnet-4-5"
    r = httpx.get(f"{PROXY}/v1/models/anthropic%2F..%2Fsecret", headers=auth)
    assert r.status_code == 404 and r.json()["error"]["type"] == "keyconnect_model_not_available", r.text
    assert raw("GET", "/api%2Fweb/me").status == 400


def test_main_host_v1_routing_table(kc, fake):
    """E487 (13.9): only `/v1/messages/count_tokens` (keyconnect-api) and the cleaned `/v1//responses` (LiteLLM)
    are routed; LiteLLM's access log has exactly that one call. Literal dot segments are refused."""
    key = member(kc)
    tag = uuid.uuid4().hex
    since = time.time() - 1
    auth = {"Authorization": f"Bearer {key}"}
    body = {"model": kc.model, "input": "hi", "messages": [{"role": "user", "content": "hi"}]}
    expect = [
        ("GET", "/v1/responses", 404),
        ("POST", "/v1/models", 404),
        ("PUT", "/v1/chat/completions", 404),
        ("POST", "/v1/messages/batches", 404),
    ]
    for method, path, status in expect:
        r = httpx.request(method, f"{PROXY}{path}?probe={tag}", headers=auth, json=body)
        assert r.status_code == status, (method, path, r.status_code)
    r = httpx.post(f"{PROXY}/v1/messages/count_tokens?probe={tag}", headers=auth, json={**body, "model": kc.model})
    assert r.headers.get("x-keyconnect-api"), (r.status_code, r.text[:200])
    r = httpx.post(
        f"{PROXY}/v1//responses?probe={tag}", headers=auth, json={"model": kc.model, "input": "hi"}, timeout=60
    )
    assert r.status_code == 200 and "x-keyconnect-api" not in r.headers, (r.status_code, r.text[:300])
    for target in (f"/v1/x/../responses?probe={tag}", f"/v1/./responses?probe={tag}"):
        assert raw("POST", target, headers={**auth, "Content-Length": "0"}).status == 404, target
    time.sleep(1)
    lines = [line for line in logs(since, "litellm", "litellm-b").splitlines() if tag in line]
    assert len(lines) == 1 and "/responses" in lines[0], lines


def test_management_paths_never_reach_litellm(kc, master_key):
    """E489 (13.10): with the master key and with a valid API key."""
    key = member(kc)
    tag = uuid.uuid4().hex
    since = time.time() - 1
    paths = ["/ui", "/sso/key/generate", "/spend/logs", "/openapi.json", "/docs", "/health/readiness", "/model/info"]
    for cred in (master_key, key):
        for path in paths:
            for method in ("GET", "POST"):
                httpx.request(method, f"{PROXY}{path}?probe={tag}", headers={"Authorization": f"Bearer {cred}"})
    time.sleep(1)
    assert tag not in logs(since, "litellm", "litellm-b")


def test_only_the_proxy_is_published_and_litellm_is_internal(stack):
    """E494 (13.14): the production setup (single-host example) publishes 80 and 443 only, by the edge module
    (`deploy.sh plan`); LiteLLM's UI port answers from a container on the compose network; the break-glass commands
    are documented."""
    example = ROOT / "docs/deploy/examples/single-host"
    env_file = example / ".env"
    template = (example / ".env.example").read_text().replace("CHANGE-ME", "x")
    created = not env_file.exists()
    if created:
        env_file.write_text(template)
    try:
        plan = subprocess.run(
            [str(ROOT / "ops/deploy.sh"), "plan", str(example / "setup.toml")],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "KEYCONNECT_PYTHON": os.environ.get("KEYCONNECT_PYTHON", sys.executable)},
        ).stdout
    finally:
        if created:
            env_file.unlink()
    published = plan.split("published:", 1)[1].strip().splitlines()
    # bare ports: every address, IPv4 and IPv6 (as 0.x published 80:80/443:443)
    assert sorted(line.strip() for line in published) == ["443 (edge-caddy)", "80 (edge-caddy)"]
    r = subprocess.run(
        [*COMPOSE, "exec", "-T", "proxy", "wget", "-q", "-O-", "http://litellm:4000/health/liveliness"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    deploy = (ROOT / "docs/deploy.md").read_text()
    # break-glass documented: the bootstrap admin and a compose exec into the running deployment's project
    assert "kc.sh bootstrap-admin" in deploy and "docker compose -p keyconnect exec" in deploy


def test_health_checks_and_status_only_healthz(stack):
    """X439 (13.47)."""
    ps = subprocess.run(
        [*COMPOSE, "ps", "--format", "json"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    rows = [json.loads(line) for line in ps.splitlines() if line.strip()]
    health = {r["Service"]: r["Health"] for r in rows}
    assert {s: health.get(s) for s in LONG} == dict.fromkeys(LONG, "healthy")
    r = httpx.get(f"{PROXY}/healthz")
    assert r.status_code == 200 and set(r.json()) == {"status"}


def test_proxy_logs_redact_queries_and_referer(stack):
    """X440 (13.48)."""
    since = time.time() - 1
    httpx.get(f"{PROXY}/api/web/auth/callback?code=c0de&state=st4te")
    httpx.get(f"{PROXY}/downloads/0.9.0/KeyConnect-Setup-0.9.0-x64.exe?sig=abc123&exp=1700000000")
    httpx.get(f"{PROXY}/api-access", headers={"Referer": f"{PROXY}/x?code=c0de"})
    time.sleep(1)
    seen = logs(since, "proxy")
    assert "/api/web/auth/callback" in seen and "/downloads/0.9.0/" in seen
    assert [s for s in ("c0de", "st4te", "abc123") if s in seen] == []
