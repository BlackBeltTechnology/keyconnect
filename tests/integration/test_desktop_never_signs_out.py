"""never-sign-users-out L2 on the real stack (web-security "Offline sessions survive upgrades and restarts"): a desktop
session made before a Keycloak restart and before `deploy.sh upgrade` (which re-runs realm-sync) still refreshes and
calls `/api/app/me` afterwards, with the same offline session in Keycloak. Restarts services: run this module alone.
"""

import subprocess

import httpx
import pytest
from desktop_kit import DESKTOP_CLIENT, CaptureProxy, Driver, Keycloak, build_driver, sign_in
from kcstack import COMPOSE, PROXY, ROOT, SLOT, wait_until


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


def _keycloak_ready() -> bool:
    try:
        r = httpx.get(f"{PROXY}/auth/realms/keyconnect/.well-known/openid-configuration", timeout=5)
        return r.status_code == 200
    except httpx.HTTPError:
        return False


def _api_ready() -> bool:
    try:
        return httpx.get(f"{PROXY}/api/public/config", timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


def _still_signed_in(d: Driver, server: CaptureProxy) -> None:
    """An app start (stored token only, no access token: one refresh), then an app call."""
    started = d.send("restart", issuer=server.issuer, client_id=DESKTOP_CLIENT, timeout=60)
    assert started.get("ok") is True, started
    me = d.send("call", method="GET", path="/api/app/me")
    assert me.get("ok") is True, me


def _sessions(keycloak: Keycloak, user_id: str) -> set[str]:
    return {s["id"] for s in keycloak.offline_sessions(user_id)}


def test_session_survives_a_keycloak_restart(keycloak):
    server, d, user = capture(), Driver(), keycloak.user("restart")
    try:
        assert sign_in(d, server, user)["answer"] == {"ok": True}
        before = _sessions(keycloak, user[0])
        assert len(before) == 1
        subprocess.run([*COMPOSE, "restart", "keycloak"], check=True, timeout=300)
        assert wait_until(_keycloak_ready, timeout=240, interval=2)
        assert _sessions(keycloak, user[0]) == before
        _still_signed_in(d, server)
    finally:
        d.close()
        server.down()


def test_session_survives_deploy_upgrade(keycloak):
    server, d, user = capture(), Driver(), keycloak.user("upgrade")
    try:
        assert sign_in(d, server, user)["answer"] == {"ok": True}
        before = _sessions(keycloak, user[0])
        # backup, then everything `up` does: realm-sync re-applies the realm file, services recreated as needed
        subprocess.run([str(ROOT / "ops/test-stack.sh"), SLOT, "deploy", "upgrade"], check=True, timeout=1800)
        assert wait_until(_keycloak_ready, timeout=240, interval=2)
        assert wait_until(_api_ready, timeout=240, interval=2)
        assert _sessions(keycloak, user[0]) == before
        _still_signed_in(d, server)
    finally:
        d.close()
        server.down()
