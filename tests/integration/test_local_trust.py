"""web-security "Being local is never trust" (keep-server-on-sign-in 3.3; the 9router CVE-2026-55641 /
CVE-2026-56675 class): a request is never let through for looking local.

Review of `server/` (2026-12-03): the client address is read in `keyconnect_api/security/ratelimit.py` only
(`X-Forwarded-For` accepted only when the TCP peer is Caddy; used for rate limits and logs) and logged in
`routes/keycloak_events.py` on a bad signature; `accounts/oauth.py` LOOPBACK_HOSTS and `accounts/generated.py`
name localhost for provider OAuth redirect URIs and the SSRF guard. None grants access. The plugin
(`server/plugin`) reads no client address. These tests pin that down through Caddy (the stack's public origin is
itself `localhost`).
"""

from urllib.parse import urlsplit

import httpx
from kcstack import PROXY

LOOPBACK = {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1", "Forwarded": "for=127.0.0.1;host=localhost"}
U = urlsplit(PROXY)


def test_model_route_without_key_from_localhost_is_refused(stack, fake):
    r = httpx.post(
        f"{PROXY}/v1/chat/completions",
        headers={"Host": f"localhost:{U.port}", **LOOPBACK},
        json={"model": "anything", "messages": [{"role": "user", "content": "hi"}]},
        timeout=30,
    )
    assert r.status_code == 401, r.text
    assert fake.requests() == []


def test_desktop_route_without_token_from_loopback_is_refused(stack):
    for headers in ({}, LOOPBACK):
        r = httpx.get(f"{PROXY}/api/app/me", headers={"X-KeyConnect-App": "1.0.0", **headers}, timeout=30)
        assert r.status_code == 401, (headers, r.status_code, r.text)
    # A host name Caddy does not serve (here 127.0.0.1) gets Caddy's empty answer: nothing reaches the api.
    r = httpx.get(
        f"{PROXY}/api/app/me", headers={"Host": f"127.0.0.1:{U.port}", "X-KeyConnect-App": "1.0.0", **LOOPBACK}
    )
    assert r.text == "" and "application/json" not in r.headers.get("content-type", ""), (r.status_code, r.text)


def test_web_route_without_session_from_loopback_is_refused(stack):
    for headers in ({}, LOOPBACK):
        r = httpx.get(f"{PROXY}/api/web/me", headers=headers, timeout=30)
        assert r.status_code == 401, (headers, r.status_code, r.text)


def test_admin_host_answers_the_same_with_loopback_headers(stack):
    target = f"http://127.0.0.1:{U.port}/ui/"
    plain = httpx.get(target, headers={"Host": f"gateway.{U.hostname}:{U.port}"}, timeout=30)
    spoof = httpx.get(
        target,
        headers={"Host": f"gateway.{U.hostname}:{U.port}", "X-Forwarded-Host": "localhost", **LOOPBACK},
        timeout=30,
    )
    assert spoof.status_code == plain.status_code, (plain.status_code, spoof.status_code)
    assert spoof.headers.get("location") == plain.headers.get("location")
    assert spoof.status_code in (302, 401, 403), spoof.status_code
