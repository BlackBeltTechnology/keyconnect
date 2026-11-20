"""WP-desktop L2 helpers: the app's Rust flows as a subprocess (`client/src-tauri/examples/l2_driver.rs`), a
capturing reverse proxy that plays the app's server (and can go offline), a scripted browser for the Keycloak
login page, and Keycloak admin calls (users, offline sessions).
"""

import html
import json
import os
import pathlib
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import httpx
from kcstack import KEYCLOAK_ADMIN, PROXY, ROOT

REALM = "keyconnect"
DESKTOP_CLIENT = "kc-desktop"
TAURI = ROOT / "client/src-tauri"
DRIVER = TAURI / "target/debug/examples/l2_driver"


def build_driver(version: str | None = None) -> pathlib.Path:
    """Build the driver; with `version`, stamped as that app version (`KC_APP_VERSION`) and copied aside."""
    env = {**os.environ, "KC_APP_VERSION": version or ""}
    subprocess.run(["cargo", "build", "--example", "l2_driver"], cwd=TAURI, check=True, env=env)
    if version is None:
        return DRIVER
    path = DRIVER.with_name(f"l2_driver-{version}")
    shutil.copy2(DRIVER, path)
    return path


class Driver:
    """One app instance. `send` returns the answer line; progress events queue up in `events`."""

    def __init__(self, path: pathlib.Path = DRIVER):
        self.proc = subprocess.Popen([str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.lines: queue.Queue[dict] = queue.Queue()
        self.events: queue.Queue[dict] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout
        for line in self.proc.stdout:
            msg = json.loads(line)
            (self.events if "event" in msg else self.lines).put(msg)

    def start(self, cmd: str, **args) -> None:
        assert self.proc.stdin
        self.proc.stdin.write(json.dumps({"cmd": cmd, **args}) + "\n")

    def answer(self, timeout: float = 30) -> dict:
        return self.lines.get(timeout=timeout)

    def send(self, cmd: str, timeout: float = 30, **args) -> dict:
        self.start(cmd, **args)
        return self.answer(timeout)

    def event(self, timeout: float = 30) -> dict:
        return self.events.get(timeout=timeout)

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait()


class CaptureProxy:
    """Plays the app's server on 127.0.0.1:<port>: forwards everything to the stack's Caddy and records each
    request (method, path, headers, form, body). `down()` closes the port (unreachable), `up()` reopens it.
    `short_tokens` rewrites token responses to `expires_in: 1` so every app call refreshes. `stubs[(method, path)]`
    answers a route itself with `(status, json)`. The event stream (`GET /api/app/events` without `since`) is
    relayed chunk by chunk: `sse_block` answers it 503, `sse_mute(s)` sends one heartbeat comment, drops the stream's
    bytes for `s` seconds, then sends another; `sse_kill()` closes the open streams; `heartbeats` counts the
    server's heartbeat comments relayed. Each request records its time `t`."""

    def __init__(self, target: str = PROXY):
        self.target = target.rstrip("/")
        self.requests: list[dict] = []
        self.short_tokens = False
        self.stubs: dict[tuple[str, str], tuple[int, object]] = {}
        self.port = 0
        self.sse_block = False
        self.heartbeats = 0
        self._mute_until = 0.0
        self._streams: set = set()
        self._srv: ThreadingHTTPServer | None = None
        self.up()

    def polls(self) -> list[dict]:
        """The app's `/api/app/events?since=` calls."""
        return [r for r in self.requests if r["path"].startswith("/api/app/events?since=")]

    def streams(self) -> list[dict]:
        """The app's event stream requests."""
        return [r for r in self.requests if r["method"] == "GET" and r["path"] == "/api/app/events"]

    def _beat(self) -> None:
        for h in list(self._streams):
            try:
                h.wfile.write(b":\n\n")
                h.wfile.flush()
            except OSError:
                pass

    def sse_mute(self, seconds: float) -> None:
        self._beat()
        self._mute_until = time.monotonic() + seconds

        def later():
            time.sleep(seconds)
            self._beat()

        threading.Thread(target=later, daemon=True).start()

    def sse_kill(self) -> None:
        for h in list(self._streams):
            try:
                h.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self._streams.clear()

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def issuer(self) -> str:
        return f"{self.origin}/auth/realms/{REALM}"

    def tokens_sent(self) -> list[dict]:
        """Form bodies of the app's token requests."""
        return [r["form"] for r in self.requests if r["path"].endswith("/openid-connect/token")]

    def up(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _forward(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                ctype = self.headers.get("Content-Type", "")
                form = (
                    {k: v[0] for k, v in parse_qs(body.decode()).items()}
                    if ctype.startswith("application/x-www-form-urlencoded")
                    else {}
                )
                owner.requests.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "headers": dict(self.headers),
                        "form": form,
                        "body": body.decode(errors="replace"),
                        "t": time.monotonic(),
                    }
                )
                stub = owner.stubs.get((self.command, self.path.split("?")[0]))
                if stub:
                    out = json.dumps(stub[1]).encode()
                    self.send_response(stub[0])
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
                    return
                skip = {"host", "content-length", "connection", "accept-encoding"}
                headers = {k: v for k, v in self.headers.items() if k.lower() not in skip}
                if self.command == "GET" and self.path == "/api/app/events":
                    return self._stream(headers)
                r = httpx.request(self.command, owner.target + self.path, headers=headers, content=body, timeout=30)
                data = r.content
                if owner.short_tokens and self.path.endswith("/openid-connect/token") and r.status_code == 200:
                    data = json.dumps({**r.json(), "expires_in": 1}).encode()
                self.send_response(r.status_code)
                for k, v in r.headers.items():
                    if k.lower() not in {"content-length", "transfer-encoding", "connection", "content-encoding"}:
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _stream(self, headers):
                if owner.sse_block:
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                timeout = httpx.Timeout(30, read=None)
                with httpx.stream("GET", owner.target + self.path, headers=headers, timeout=timeout) as r:
                    self.send_response(r.status_code)
                    for k, v in r.headers.items():
                        if k.lower() not in {"content-length", "transfer-encoding", "connection"}:
                            self.send_header(k, v)
                    self.end_headers()
                    owner._streams.add(self)
                    try:
                        for chunk in r.iter_raw():
                            if self not in owner._streams:
                                break
                            if time.monotonic() >= owner._mute_until:
                                owner.heartbeats += sum(1 for x in chunk.split(b"\n") if x.startswith(b":"))
                                self.wfile.write(chunk)
                                self.wfile.flush()
                    except OSError:
                        pass
                    finally:
                        owner._streams.discard(self)

            do_GET = do_POST = do_PUT = do_DELETE = _forward

        srv = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self._srv = srv

    def down(self) -> None:
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()
            self._srv = None


class _AdminToken(httpx.Auth):
    """Bootstrap admin bearer token, fetched again when Keycloak answers 401 (it lives 60 s; a module that builds
    several desktop drivers first outlives it)."""

    def __init__(self, stack: dict):
        self.stack, self.token = stack, ""

    def _fetch(self) -> None:
        tok = httpx.post(
            f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": self.stack.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
                "password": self.stack["KC_BOOTSTRAP_ADMIN_PASSWORD"],
            },
        )
        tok.raise_for_status()
        self.token = tok.json()["access_token"]

    def auth_flow(self, request):
        if not self.token:
            self._fetch()
        request.headers["Authorization"] = f"Bearer {self.token}"
        response = yield request
        if response.status_code == 401:
            self._fetch()
            request.headers["Authorization"] = f"Bearer {self.token}"
            yield request


class Keycloak:
    """Admin calls on the `keyconnect` realm (bootstrap admin, test port)."""

    def __init__(self, stack: dict):
        self.admin = httpx.Client(
            base_url=f"{KEYCLOAK_ADMIN}/admin/realms/{REALM}", auth=_AdminToken(stack), timeout=15
        )
        self.desktop = self.admin.get("/clients", params={"clientId": DESKTOP_CLIENT}).json()[0]["id"]

    def user(self, prefix: str = "desk") -> tuple[str, str, str]:
        """New user with a password; returns (id, username, password)."""
        name, password = f"{prefix}-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
        r = self.admin.post(
            "/users",
            json={
                "username": name,
                "enabled": True,
                "email": f"{name}@test.invalid",
                "emailVerified": True,
                "firstName": "Ana",
                "lastName": "Test",
                "credentials": [{"type": "password", "value": password, "temporary": False}],
            },
        )
        r.raise_for_status()
        return r.headers["Location"].rsplit("/", 1)[1], name, password

    def offline_sessions(self, user_id: str) -> list[dict]:
        r = self.admin.get(f"/users/{user_id}/offline-sessions/{self.desktop}")
        r.raise_for_status()
        return r.json()


def browser_login(authorize_url: str, username: str, password: str) -> httpx.Response:
    """The system browser: open the authorize URL on the stack's public origin, submit the login form and
    follow the redirect to the app's loopback listener. Returns the loopback's answer."""
    u = urlsplit(authorize_url)
    with httpx.Client(timeout=30, follow_redirects=True) as b:
        page = b.get(f"{PROXY}{u.path}?{u.query}")
        page.raise_for_status()
        m = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page.text) or re.search(
            r'action="([^"]*login-actions/authenticate[^"]*)"', page.text
        )
        assert m, page.text[:500]
        # Keycloak marks its cookies Secure; browsers send them to http://localhost anyway, httpx does not.
        cookie = "; ".join(f"{c.name}={c.value}" for c in b.cookies.jar)
        done = b.post(
            html.unescape(m.group(1)),
            data={"username": username, "password": password, "credentialId": ""},
            headers={"Cookie": cookie},
            follow_redirects=False,
        )
        assert done.status_code == 302, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", done.text))[-800:]
        return httpx.get(done.headers["Location"], timeout=10)


def sign_in(driver: Driver, server: CaptureProxy, kc_user: tuple[str, str, str], label: str = "test-mac") -> dict:
    """Full app sign-in through the browser; returns {'authorize': url, 'loopback': response, 'answer': ...}."""
    driver.start("sign_in", server=server.origin, issuer=server.issuer, client_id=DESKTOP_CLIENT, label=label)
    url = driver.event()["url"]
    loop = browser_login(url, kc_user[1], kc_user[2])
    return {"authorize": url, "loopback": loop, "answer": driver.answer()}
