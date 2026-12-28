"""L2 admin gate with the real realm: step-up to a second factor (enrolment for unenrolled admins), the
host-scoped gate session, forward_auth admitting an admin to `gateway.<domain>` and refusing a member (the only
admin host: keyconnect-owns-membership removed `kcadmin.<domain>`).

Tasks 10.77 (X328), 5.10 (E198 enrol case), 10.48 (E3006 password-only refused), 10.17 (admitted half).
"""

import hashlib
import hmac
import html
import re
import struct
import time
import uuid
from urllib.parse import urlsplit

import httpx
import kcmembership as members
import pytest
from kcstack import KEYCLOAK_ADMIN, PROXY, wait_until
from test_websec_bff import reset_signin_limit

U = urlsplit(PROXY)
DOMAIN, PORT = U.hostname, U.port or 80
GW = f"gateway.{DOMAIN}"
REALM = "keyconnect"


def totp(raw_secret: str, at: float | None = None) -> str:
    """RFC 6238 (SHA-1, 6 digits, 30 s) over Keycloak's raw `totpSecret` (the QR code carries its base32)."""
    key = raw_secret.encode()
    counter = int((at or time.time()) // 30)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = mac[-1] & 0x0F
    return f"{(struct.unpack('>I', mac[o : o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


class HostBrowser:
    """A browser on the admin host (`gateway.`, resolved to 127.0.0.1) plus the main host's /auth."""

    def __init__(self):
        self.http = httpx.Client(timeout=30, follow_redirects=False)
        self.jar: dict[str, str] = {}

    def go(self, method: str, url: str, **kw) -> httpx.Response:
        u = urlsplit(url)
        target = f"http://127.0.0.1:{PORT}{u.path}" + (f"?{u.query}" if u.query else "")
        headers = {"Host": u.netloc, **kw.pop("headers", {})}
        if self.jar:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar.items())
        r = self.http.request(method, target, headers=headers, **kw)
        for raw in r.headers.get_list("set-cookie"):
            name, _, rest = raw.partition("=")
            if re.search(r"(?i)max-age=0\b", raw):
                self.jar.pop(name, None)
            else:
                self.jar[name] = rest.split(";", 1)[0]
        return r


def form_action(page: str) -> str:
    m = re.search(r'<form[^>]*action="([^"]+)"', page)
    assert m, page[:400]
    return html.unescape(m.group(1))


@pytest.fixture(scope="module")
def admin_api(stack) -> httpx.Client:
    tok = httpx.post(
        f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": stack.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
            "password": stack["KC_BOOTSTRAP_ADMIN_PASSWORD"],
        },
    )
    tok.raise_for_status()
    return httpx.Client(
        base_url=f"{KEYCLOAK_ADMIN}/admin/realms/{REALM}",
        headers={"Authorization": f"Bearer {tok.json()['access_token']}"},
        timeout=15,
    )


def make_user(admin_api, admin: bool) -> tuple[str, str, str]:
    name, password = f"gate-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
    r = admin_api.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@example.com",  # LiteLLM SSO refuses reserved domains
            "emailVerified": True,
            "firstName": "Gate",
            "lastName": "Admin",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    if admin:
        members.grant(uid)
    return uid, name, password


def start_gate(b: HostBrowser, username: str, password: str, url: str = "") -> httpx.Response:
    """Opens the admin host, follows to Keycloak (one check: `acr_values=pwd` for a browser the gate does not know,
    8.3), submits the password; returns Keycloak's next answer (the redirect to the gate callback)."""
    r = b.go("GET", url or f"http://{GW}:{PORT}/ui/")
    assert r.status_code == 302 and "/api/web/auth/gate/login" in r.headers["location"]
    r = b.go("GET", r.headers["location"])
    assert r.status_code == 302 and "acr_values=pwd" in r.headers["location"]
    page = b.go("GET", r.headers["location"])
    assert page.status_code == 200 and "kc-form-login" in page.text
    return b.go("POST", form_action(page.text), data={"username": username, "password": password, "credentialId": ""})


def second_check(b: HostBrowser, answer: httpx.Response) -> httpx.Response:
    """The gate callback of a level-1 sign-in of an admin whose second check is due: one step-up round to Keycloak
    with `acr_values=mfa`; returns Keycloak's answer (enrolment or the code page, no password form)."""
    assert answer.status_code == 302 and "/api/web/auth/gate/callback" in answer.headers["location"], answer.text[:300]
    cb = b.go("GET", answer.headers["location"])
    assert cb.status_code == 302 and "acr_values=mfa" in cb.headers["location"], cb.text[:300]
    assert "__Host-kc-gate" not in b.jar
    return b.go("GET", cb.headers["location"])


def enrol_totp(b: HostBrowser, answer: httpx.Response) -> httpx.Response:
    """Keycloak's CONFIGURE_TOTP required action: read the secret, answer with a valid code."""
    assert answer.status_code == 302 and "execution=CONFIGURE_TOTP" in answer.headers["location"], answer.text[:300]
    page = b.go("GET", answer.headers["location"])
    m = re.search(r'name="totpSecret" value="([^"]+)"', page.text)
    assert m, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page.text))[:600]
    return b.go(
        "POST", form_action(page.text), data={"totp": totp(m.group(1)), "totpSecret": m.group(1), "userLabel": "test"}
    )


def test_unenrolled_admin_enrols_then_gets_the_admin_site(admin_api):
    """X328 (10.77) / E198 (5.10): no second factor -> Keycloak asks to set one up; then the gate admits."""
    _uid, name, password = make_user(admin_api, admin=True)
    b = HostBrowser()
    done = enrol_totp(b, second_check(b, start_gate(b, name, password)))  # Keycloak's enrol required action first
    assert done.status_code == 302 and "/api/web/auth/gate/callback" in done.headers["location"], done.text[:300]
    cb = b.go("GET", done.headers["location"])
    assert cb.status_code == 302, cb.text
    assert "__Host-kc-gate" in b.jar
    _seat(_uid)
    assert wait_until(lambda: b.go("GET", f"http://{GW}:{PORT}/key/list").status_code != 403, 15)  # admitted


def test_member_is_refused_by_the_gate(admin_api):
    """E198 (no role): a member gets no admin session, and is never asked to set up a second check (8.3)."""
    _uid, name, password = make_user(admin_api, admin=False)
    b = HostBrowser()
    done = start_gate(b, name, password)
    assert "/api/web/auth/gate/callback" in done.headers["location"]
    cb = b.go("GET", done.headers["location"])
    assert cb.status_code == 403 and "__Host-kc-gate" not in b.jar


def test_kc_sessions_keeps_only_user_rights_and_the_gate_refuses_a_group_admin(admin_api):
    """keyconnect-owns-membership D6: `kc-sessions` holds only manage-users/view-users and view-events (sign-in failure
    alert); a KeyConnect group admin with a second factor gets no admin session (the gate needs `keyconnect-admin`)."""
    client = admin_api.get("/clients", params={"clientId": "kc-sessions"}).json()[0]
    sa = admin_api.get(f"/clients/{client['id']}/service-account-user").json()
    rm = admin_api.get("/clients", params={"clientId": "realm-management"}).json()[0]
    granted = admin_api.get(f"/users/{sa['id']}/role-mappings/clients/{rm['id']}").json()
    assert {r["name"] for r in granted} == {"manage-users", "view-users", "view-events"}
    uid, name, password = make_user(admin_api, admin=False)
    members.home(uid, members.group(f"gate-{uid[:6]}"))
    members.grant(uid, members.GROUP_ADMIN)
    b = HostBrowser()
    cb = b.go("GET", start_gate(b, name, password).headers["location"])  # no second check for a group admin
    assert cb.status_code == 403 and "__Host-kc-gate" not in b.jar


def test_level_one_keycloak_session_is_sent_to_the_second_factor_step(admin_api):
    """E3006 (10.48): an admin signed in to the web client with a password only (Keycloak session `acr` 1, the
    remembered-device case) opens `gateway.`: no admin session, Keycloak asks for the second factor (no password
    form again); after it the gate session is issued."""
    reset_signin_limit()
    _uid, name, password = make_user(admin_api, admin=True)
    b = HostBrowser()
    r = b.go("GET", f"http://{DOMAIN}:{PORT}/api/web/auth/login")
    page = b.go("GET", r.headers["location"])
    done = b.go("POST", form_action(page.text), data={"username": name, "password": password, "credentialId": ""})
    assert done.status_code == 302 and "/api/web/auth/callback" in done.headers["location"], done.text[:300]
    assert b.go("GET", done.headers["location"]).status_code == 302 and "__Host-kc-session" in b.jar
    r = b.go("GET", f"http://{GW}:{PORT}/ui/")
    r = b.go("GET", r.headers["location"])  # gate login -> Keycloak with acr_values=pwd (unknown browser)
    answer = b.go("GET", r.headers["location"])  # the Keycloak session is level 1: straight back to the callback
    answer = second_check(b, answer)  # no record: the callback asks Keycloak for level 2
    assert "kc-form-login" not in answer.text and "__Host-kc-gate" not in b.jar
    cb = b.go("GET", enrol_totp(b, answer).headers["location"])
    assert cb.status_code == 302 and "__Host-kc-gate" in b.jar


SEAT = """
import asyncio, sys
from sqlalchemy import update
from keyconnect_api.db.models import User
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s:
        await s.execute(update(User).where(User.id == sys.argv[1]).values(litellm_user_id=sys.argv[1]))
        await s.commit()
    print("ok")
asyncio.run(main())
"""


def _seat(uid: str) -> None:
    import subprocess

    from kcstack import COMPOSE

    seat = [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", SEAT, uid]
    ok = lambda: subprocess.run(seat, check=False, capture_output=True, text=True).stdout.strip() == "ok"  # noqa: E731
    assert wait_until(ok, 30)


def test_keyconnect_owned_writes_refused_through_the_real_edge(admin_api):
    """Change group-admins-and-admin-plugin D10/D11 through the stack's edge: a seated admin with a gate session
    reads LiteLLM's keys, but a key write, an access group write, and a UI-settings write are
    refused by the gate (403 from keyconnect-api) and never reach LiteLLM; the admin pause path stays open."""
    uid, name, password = make_user(admin_api, admin=True)
    b = HostBrowser()
    done = enrol_totp(b, second_check(b, start_gate(b, name, password, url=f"http://{GW}:{PORT}/ui/")))
    cb = b.go("GET", done.headers["location"])
    assert cb.status_code == 302 and "__Host-kc-gate" in b.jar
    _seat(uid)
    assert wait_until(lambda: b.go("GET", f"http://{GW}:{PORT}/key/list").status_code != 403, 15)  # seated: reads pass
    for method, path in (
        ("POST", "/key/generate"),
        ("POST", "/v1/access_group"),
        ("PATCH", "/update/ui_settings"),
        ("POST", "/%6bey/generate"),
    ):
        r = b.go(method, f"http://{GW}:{PORT}{path}", json={})
        assert r.status_code == 403, (method, path, r.status_code, r.text[:200])
        assert r.json()["error"]["message"] == "Managed by KeyConnect: change this in the KeyConnect workspace"
    r = b.go("POST", f"http://{GW}:{PORT}/model/update", json={})
    assert r.status_code != 403, r.text[:200]  # reaches LiteLLM (which rejects the empty body itself)
    # LiteLLM's MCP gateway stays reachable for a realm admin behind the gate (edge-route-contract "LiteLLM MCP only
    # for admins"; the main host answers 404 for it, kcdeploy verify management-paths)
    for method, path in (("GET", "/mcp-rest/tools/list"), ("GET", "/v1/mcp/server")):
        r = b.go(method, f"http://{GW}:{PORT}{path}")
        assert r.status_code not in (302, 403, 404) and "x-keyconnect-origin" not in r.headers, (path, r.status_code)
