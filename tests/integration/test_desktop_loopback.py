"""WP-desktop L2: the provider login loopback listener of the signed-in app (tasks 12.30, 12.49).

`POST /api/app/logins` and its redirect/cancel routes are answered by `CaptureProxy.stubs` with the OpenAPI shapes
so the provider's fixed port (1455 in the scenarios) can be a free port picked per test (parallel stacks do not
collide); everything else (Keycloak sign-in) runs against the stack. The real routes with a shipped definition's
port are covered by `test_desktop_accounts.py` (12.28).
"""

import json
import socket
import subprocess

import httpx
import pytest
from desktop_kit import CaptureProxy, Driver, Keycloak, build_driver, sign_in

LOGIN = "/api/app/logins"


@pytest.fixture(scope="module")
def keycloak(stack) -> Keycloak:
    build_driver()
    return Keycloak(stack)


@pytest.fixture
def server():
    s = CaptureProxy()
    yield s
    s.down()


@pytest.fixture
def app(keycloak, server):
    d = Driver()
    assert sign_in(d, server, keycloak.user())["answer"] == {"ok": True}
    yield d
    d.close()


def free_port() -> int:
    """A port free on 127.0.0.1 and ::1."""
    while True:
        with socket.socket() as s4:
            s4.bind(("127.0.0.1", 0))
            port = s4.getsockname()[1]
            try:
                with socket.socket(socket.AF_INET6) as s6:
                    s6.bind(("::1", port))
                return port
            except OSError:
                continue


def stub_login(server: CaptureProxy, port: int) -> None:
    server.stubs[("POST", LOGIN)] = (
        200,
        {
            "login_id": "l1",
            "kind": "browser",
            "authorize_url": "https://provider.invalid/oauth/authorize?client_id=x&state=s1",
            "loopback_port": port,
            "redirect_path": "/auth/callback",
            "device": None,
        },
    )
    server.stubs[("POST", f"{LOGIN}/l1/redirect")] = (
        200,
        {"login_id": "l1", "status": "done", "account_id": None, "message": None},
    )
    server.stubs[("DELETE", f"{LOGIN}/l1")] = (200, {})


def calls(server: CaptureProxy, method: str, path: str) -> list[dict]:
    return [r for r in server.requests if r["method"] == method and r["path"] == path]


def listening(pid: int) -> set[str]:
    out = subprocess.run(  # lsof exits 1 when nothing listens
        ["lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN", "-Fn"],
        check=False,
        capture_output=True,
        text=True,
    ).stdout
    return {line[1:] for line in out.splitlines() if line.startswith("n")}


def lan_ip() -> str | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # no packet is sent
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") else ip


def test_listener_surface_and_checks(app, server):
    """12.30 (E471): sockets only on 127.0.0.1 and ::1; LAN refused; wrong path or state 404 and nothing posted;
    the right redirect is posted once."""
    port = free_port()
    stub_login(server, port)
    app.start("provider_login", body={"provider_id": "claude-max"})
    assert app.event()["url"].startswith("https://provider.invalid/")
    assert listening(app.proc.pid) == {f"127.0.0.1:{port}", f"[::1]:{port}"}
    if ip := lan_ip():
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection((ip, port), timeout=5).close()
    base = f"http://127.0.0.1:{port}"
    assert httpx.get(f"{base}/other?state=s1", timeout=5).status_code == 404
    assert httpx.get(f"{base}/auth/callback?state=s2", timeout=5).status_code == 404
    assert calls(server, "POST", f"{LOGIN}/l1/redirect") == []
    assert httpx.get(f"{base}/auth/callback?state=s1&code=c", timeout=5).status_code == 200
    assert app.answer()["ok"] is True
    (posted,) = calls(server, "POST", f"{LOGIN}/l1/redirect")
    assert listening(app.proc.pid) == set()
    assert json.loads(posted["body"])["redirect_url"].endswith("/auth/callback?state=s1&code=c")


@pytest.mark.parametrize("busy", ["127.0.0.1", "::1", None])
def test_port_in_use(app, server, busy):
    """12.49 (E4010): port taken on 127.0.0.1 only or ::1 only shows "Port N is in use by another program" and
    cancels the login; free on both listens on both families."""
    port = free_port()
    stub_login(server, port)
    holder = None
    if busy:
        holder = socket.socket(socket.AF_INET6 if ":" in busy else socket.AF_INET)
        holder.bind((busy, port))
        holder.listen()
    try:
        app.start("provider_login", body={"provider_id": "claude-max"})
        if busy:
            assert app.answer() == {
                "error": "port_busy",
                "message": f"Port {port} is in use by another program",
                "port_busy": True,
                "device_code": False,  # no "Use a code instead" without the provider's device_code_fallback
            }
            assert len(calls(server, "DELETE", f"{LOGIN}/l1")) == 1
        else:
            app.event()
            assert listening(app.proc.pid) == {f"127.0.0.1:{port}", f"[::1]:{port}"}
            httpx.get(f"http://127.0.0.1:{port}/auth/callback?state=s1&code=c", timeout=5)
            assert app.answer()["ok"] is True
    finally:
        if holder:
            holder.close()
