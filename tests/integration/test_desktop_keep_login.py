"""desktop-keep-login L2 on the real Keycloak: a start without remembered values resumes from the server's config,
and a second sign-in revokes only the replaced offline session (Keycloak <= 26.0 revoked every offline session of
the client; the pinned 26.8 revokes per session, so the new session must survive).
"""

import httpx
import pytest
from desktop_kit import DESKTOP_CLIENT, CaptureProxy, Driver, Keycloak, build_driver, sign_in
from kcstack import PROXY, wait_until


@pytest.fixture(scope="module")
def keycloak(stack) -> Keycloak:
    build_driver()
    return Keycloak(stack)


def capture() -> CaptureProxy:
    """A server whose public config names its own origin as issuer (as the shell sees a real server)."""
    s = CaptureProxy()
    s.stubs[("GET", "/api/public/config")] = (
        200,
        {**httpx.get(f"{PROXY}/api/public/config").json(), "issuer": s.issuer},
    )
    return s


def test_second_sign_in_revokes_only_the_replaced_session(keycloak):
    server, d, user = capture(), Driver(), keycloak.user()
    try:
        assert sign_in(d, server, user)["answer"] == {"ok": True}
        first = {s["id"] for s in keycloak.offline_sessions(user[0])}
        assert len(first) == 1
        assert sign_in(d, server, user)["answer"] == {"ok": True}
        assert wait_until(lambda: {s["id"] for s in keycloak.offline_sessions(user[0])} - first != set(), timeout=10)
        assert wait_until(lambda: len(keycloak.offline_sessions(user[0])) == 1, timeout=10), keycloak.offline_sessions(
            user[0]
        )
        # The kept session is the new one, and it still refreshes: a start (no access token) then an app call.
        started = d.send("restart", issuer=server.issuer, client_id=DESKTOP_CLIENT)
        assert started.get("ok") is True, started
        assert d.send("call", method="GET", path="/api/app/me").get("ok") is True
    finally:
        d.close()
        server.down()


def test_start_without_remembered_values_resumes_from_config(keycloak):
    """Install from before the fix: no issuer or client id remembered; one config read, signed in, no sign-in."""
    server, d, user = capture(), Driver(), keycloak.user()
    try:
        assert sign_in(d, server, user)["answer"] == {"ok": True}
        before = len(server.requests)
        started = d.send("restart", issuer="", client_id="")
        assert started.get("ok") is True, started
        assert d.send("call", method="GET", path="/api/app/me").get("ok") is True
        reads = [r for r in server.requests[before:] if r["path"] == "/api/public/config"]
        assert len(reads) == 1
    finally:
        d.close()
        server.down()


def test_start_with_issuer_on_another_host_never_sends_the_token_there(keycloak):
    server, other, d, user = capture(), CaptureProxy(), Driver(), keycloak.user()
    try:
        assert sign_in(d, server, user)["answer"] == {"ok": True}
        started = d.send("restart", issuer=other.issuer, client_id=DESKTOP_CLIENT)
        assert started.get("ok") is True, started
        assert d.send("call", method="GET", path="/api/app/me").get("ok") is True
        assert other.requests == []
    finally:
        d.close()
        server.down()
        other.down()
