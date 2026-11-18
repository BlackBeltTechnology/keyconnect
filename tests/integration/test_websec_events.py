"""L2 web-security: the desktop event stream re-checks the session (tasks 10.54, 10.55).

Real kc-desktop tokens (`desktop_token`), WP-sharing's `/api/app/events` through Caddy. A device revoke, a group
move, a role change and an app sign-out each close the user's open stream well inside the 5-minute bound.
"""

import threading
import time
import uuid

import httpx
from kcstack import PROXY, wait_until
from test_websec_bff import Browser, admin, desktop_token, group  # noqa: F401 (fixtures)

APP = {"X-KeyConnect-App": "1.0.0"}
LIMIT_S = 300


def new_user(admin, gid: str) -> dict:  # noqa: F811
    name, password = f"wse-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
    r = admin.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@test.invalid",
            "emailVerified": True,
            "firstName": "Ev",
            "lastName": "Websec",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    admin.put(f"/users/{uid}/groups/{gid}").raise_for_status()
    return {"id": uid, "username": name, "password": password}


def app_signed_in(u: dict, label: str) -> dict[str, str]:
    h = {"Authorization": f"Bearer {desktop_token(u)}", **APP}
    r = httpx.put(f"{PROXY}/api/app/device", headers=h, json={"label": label, "app_version": "1.0.0"})
    assert r.status_code == 200, r.text
    return h


class Stream:
    """An open `/api/app/events` stream read in the background; `closed_at` is set when the server ends it."""

    def __init__(self, headers: dict[str, str]):
        self.headers, self.lines = headers, []
        self.opened = threading.Event()
        self.closed_at: float | None = None
        threading.Thread(target=self._read, daemon=True).start()
        assert self.opened.wait(30), "stream did not open"

    def _read(self) -> None:
        try:
            with httpx.stream("GET", f"{PROXY}/api/app/events", headers=self.headers, timeout=None) as r:
                assert r.status_code == 200
                self.opened.set()
                for line in r.iter_lines():
                    self.lines.append(line)
        except httpx.HTTPError:
            pass
        self.closed_at = time.monotonic()


def _new_group(admin, prefix: str) -> str:  # noqa: F811
    r = admin.post("/groups", json={"name": f"{prefix}-{uuid.uuid4().hex[:6]}"})
    r.raise_for_status()
    return r.headers["Location"].rsplit("/", 1)[1]


def test_revoked_device_is_refused_and_its_stream_closes(admin, group):  # noqa: F811
    """P307 (10.54): an app calling `/api/app/accounts` every 10 s with an open stream; the user revokes the device
    in the web client: 401 and the stream closed within 300 s (here: within seconds)."""
    u = new_user(admin, group[0])
    h = app_signed_in(u, "MacBook Pro")
    assert httpx.get(f"{PROXY}/api/app/accounts", headers=h).status_code == 200
    s = Stream(h)
    b = Browser()
    b.sign_in(u["username"], u["password"])
    dev = next(d for d in b.get("/api/web/devices").json() if d["label"] == "MacBook Pro")
    t0 = time.monotonic()
    r = b.request("DELETE", f"/api/web/devices/{dev['id']}", headers={"X-CSRF-Token": b.csrf()})
    assert r.status_code == 204, r.text

    def refused() -> bool:
        return httpx.get(f"{PROXY}/api/app/accounts", headers=h).status_code == 401

    assert wait_until(refused, timeout=LIMIT_S, interval=10)
    assert wait_until(lambda: s.closed_at is not None, timeout=LIMIT_S, interval=1)
    assert s.closed_at is not None and s.closed_at - t0 <= LIMIT_S


def test_twenty_streams_close_after_their_change(admin, group):  # noqa: F811
    """P308 (10.55): 20 open streams; 8 users moved to another group, 4 given the admin role, 8 apps signed out:
    every stream closed within 5 minutes of its change, 20/20."""
    other = _new_group(admin, "wse-to")
    users = [new_user(admin, group[0]) for _ in range(20)]
    heads = [app_signed_in(u, f"Laptop {i}") for i, u in enumerate(users)]
    streams = [Stream(h) for h in heads]
    role = admin.get("/roles/keyconnect-admin").json()
    changed: list[float] = []
    try:
        for i, (u, h) in enumerate(zip(users, heads, strict=True)):
            if i < 8:
                admin.delete(f"/users/{u['id']}/groups/{group[0]}").raise_for_status()
                admin.put(f"/users/{u['id']}/groups/{other}").raise_for_status()
            elif i < 12:
                admin.post(f"/users/{u['id']}/role-mappings/realm", json=[role]).raise_for_status()
            else:
                assert httpx.post(f"{PROXY}/api/app/signout", headers=h).status_code == 204
            changed.append(time.monotonic())
        assert wait_until(lambda: all(s.closed_at is not None for s in streams), timeout=LIMIT_S + 10, interval=1), [
            i for i, s in enumerate(streams) if s.closed_at is None
        ]
        late = [i for i, s in enumerate(streams) if s.closed_at is None or s.closed_at - changed[i] > LIMIT_S]
        assert late == []
    finally:
        for u in users[8:12]:
            admin.request("DELETE", f"/users/{u['id']}/role-mappings/realm", json=[role])
