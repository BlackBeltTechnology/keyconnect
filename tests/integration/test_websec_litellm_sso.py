"""L2: LiteLLM admin site behind the gate signs a seated admin in with its own SSO (client `litellm-admin`)
silently, because the Keycloak session from the gate sign-in exists (task 5.5). Branding comes from LiteLLM's
env only. At most 5 admins hold a LiteLLM seat (5.75 X133, 5.15 E1013).
"""

import re
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import kcmembership as members
import pytest
from kcstack import COMPOSE, LITELLM, PROXY, ROOT, api_replicas, wait_until
from test_sync_admin import _clear_admins, _litellm_user, rkc  # noqa: F401 (fixture)
from test_sync_events import admin_client, full_sync
from test_websec_bff import reset_signin_limit
from test_websec_gate import DOMAIN, PORT, HostBrowser, enrol_totp, make_user, second_check, start_gate
from test_websec_stack import logs

GW = f"http://gateway.{DOMAIN}:{PORT}"
BRAND = Path(ROOT) / "ops" / "brand"


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


def gate_signed_in(kc, clear: bool = True) -> tuple[HostBrowser, str]:
    """An admin with a gate session on `gateway.` (Keycloak session cookies in the same jar); seated unless the
    5 seats are taken."""
    if clear:
        _clear_admins(kc)  # the 5-seat cap must not be filled by earlier runs on this slot
        full_sync()
    uid, name, password = make_user(kc, admin=True)
    full_sync()
    b = HostBrowser()
    reset_signin_limit()  # several sign-ins from one IP within a minute
    # one check first; the gate callback sends a new admin back for level 2 (enrolment), never a session before it
    done = enrol_totp(b, second_check(b, start_gate(b, name, password, f"{GW}/ui/")))
    assert b.go("GET", done.headers["location"]).status_code == 302 and "__Host-kc-gate" in b.jar
    return b, uid


def litellm_sso(b: HostBrowser) -> httpx.Response:
    """LiteLLM's SSO start; returns the first answer that is not a redirect inside the SSO round trip."""
    r = b.go("GET", f"{GW}/sso/key/generate")
    while r.status_code in (302, 303, 307) and "/ui" not in urlsplit(r.headers["location"]).path:
        r = b.go("GET", r.headers["location"])
    return r


def litellm_users(litellm_admin) -> int:
    return len(litellm_admin["a"].get("/user/list", params={"page": 1, "page_size": 100}).json()["users"])


def api_log() -> str:
    return subprocess.run(
        [*COMPOSE, "logs", "--since", "5m", "keyconnect-api"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout


def test_seated_admin_signs_in_to_litellm_without_credentials(kc, litellm_admin):
    """5.5: gate session -> `/sso/key/generate` -> Keycloak answers without a form -> LiteLLM session."""
    b, uid = gate_signed_in(kc)
    assert _litellm_user(litellm_admin, uid)["user_role"] == "proxy_admin"
    r = b.go("GET", f"{GW}/sso/key/generate")
    assert r.status_code in (302, 303, 307), r.text[:300]
    auth = urlsplit(r.headers["location"])
    q = parse_qs(auth.query)
    assert auth.path.endswith("/protocol/openid-connect/auth") and q["client_id"] == ["litellm-admin"]
    assert q["redirect_uri"] == [f"{GW}/sso/callback"]
    r = b.go("GET", r.headers["location"])  # Keycloak: existing session, no login form
    assert r.status_code == 302 and r.headers["location"].startswith(f"{GW}/sso/callback?"), r.text[:300]
    r = b.go("GET", r.headers["location"])
    assert r.status_code in (302, 303, 307), r.text[:500]
    assert "token" in b.jar, r.headers
    assert urlsplit(r.headers["location"]).path.startswith("/ui")


def test_master_key_login_never_reaches_litellm(kc, stack):
    """5.5: with a gate session, LiteLLM's UI password/master-key login is refused at the gate."""
    b, _uid = gate_signed_in(kc)
    for path in ("/login", "/v2/login", "/v3/login"):
        r = b.go("POST", f"{GW}{path}", data={"username": "admin", "password": stack["LITELLM_MASTER_KEY"]})
        assert r.status_code == 403 and "token" not in b.jar


def test_branding_from_env(kc):
    """5.5: LiteLLM serves the KeyConnect logo (light and dark) and favicon set through its env."""
    b, _uid = gate_signed_in(kc)
    for path, asset in (
        ("/get_image", "logo-light.png"),
        ("/get_image?theme=dark", "logo-dark.png"),
        ("/get_favicon", "favicon.ico"),
    ):
        r = b.go("GET", f"{GW}{path}")
        assert r.status_code == 200 and r.content == (BRAND / asset).read_bytes(), path


def drop_default_user(stack) -> None:
    httpx.post(
        f"{LITELLM['a']}/user/delete",
        headers={"Authorization": f"Bearer {stack['LITELLM_MASTER_KEY']}"},
        json={"user_ids": ["default_user_id"]},
    )


@pytest.fixture(scope="module")
def six_admins(kc, rkc, stack):  # noqa: F811
    """Admins granted in order 1..6, each with a gate session on `gateway.`."""
    drop_default_user(stack)  # LiteLLM's master-key identity row (break-glass logins) would hold a seat
    _clear_admins(kc)
    full_sync()
    out = []
    for _ in range(6):
        b, uid = gate_signed_in(kc, clear=False)
        assert wait_until(lambda u=uid: rkc.hget(f"kc:user:{u}", "is_admin") == "1", timeout=10)
        out.append((b, uid))
    return out


def test_first_five_admins_get_litellm_sso_sixth_refused(six_admins, litellm_admin):
    """X133 (5.75): admins 1-5 signed in by LiteLLM's SSO; admin 6 refused; LiteLLM user count 5; logged."""
    for b, _uid in six_admins[:5]:
        r = litellm_sso(b)
        assert "token" in b.jar and urlsplit(r.headers["location"]).path.startswith("/ui"), r.text[:300]
    b6, uid6 = six_admins[5]
    r = b6.go("GET", f"{GW}/sso/key/generate")
    assert r.status_code == 403 and "LiteLLM admin seats are full" in r.text and "token" not in b6.jar
    assert litellm_users(litellm_admin) == 5
    assert f"admin {uid6} refused on gateway.{DOMAIN}: LiteLLM admin seats are full" in api_log()


def test_freed_seat_goes_to_the_sixth_only_after_the_delete(kc, rkc, six_admins, litellm_admin):  # noqa: F811
    """E1013 (5.15): admin 2 loses the role while LiteLLM's user delete is held up: admin 6 still refused;
    once the delete is done admin 6 is admitted; LiteLLM never has more than 5 users."""
    _b2, uid2 = six_admins[1]
    b6, _uid6 = six_admins[5]
    subprocess.run([*COMPOSE, "pause", "litellm", "litellm-b"], cwd=ROOT, check=True, capture_output=True)
    try:
        members.drop_admin(uid2)
        assert wait_until(lambda: rkc.hget(f"kc:user:{uid2}", "is_admin") == "0", timeout=10)
        r = b6.go("GET", f"{GW}/ui/")
        assert r.status_code == 403 and "LiteLLM admin seats are full" in r.text
    finally:
        subprocess.run([*COMPOSE, "unpause", "litellm", "litellm-b"], cwd=ROOT, check=True, capture_output=True)
    assert litellm_users(litellm_admin) <= 5
    full_sync()
    assert litellm_users(litellm_admin) == 5
    r = litellm_sso(b6)
    assert "token" in b6.jar and urlsplit(r.headers["location"]).path.startswith("/ui"), r.text[:300]


OWNED = [  # KeyConnect writes these itself: the gate refuses them on the admin host (edge-route-contract)
    ("POST", "/key/generate"),
    ("POST", "/model/new"),
    ("POST", "/team/new"),
    ("POST", "/user/new"),
]
MANAGEMENT = [
    *OWNED,
    ("POST", "/reload/model_cost_map"),
    ("POST", "/config/update"),
    ("GET", "/global/spend"),
    ("GET", "/spend/logs"),
]


def _api_ips() -> set[str]:
    """keyconnect-api replicas' addresses: their own LiteLLM admin calls (admin seat sync: `/user/new`) are not
    requests that came through the proxy."""
    ids = subprocess.run(
        [*COMPOSE, "ps", "-q", *api_replicas()], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    fmt = "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}"
    out = subprocess.run(["docker", "inspect", "-f", fmt, *ids], capture_output=True, text=True, check=True)
    return set(out.stdout.split())


def _reached(since: float) -> list[str]:
    # access log line (JSON): `"message": "172.18.0.2:35278 - \\"POST /user/new HTTP/1.1\\" 200"`
    ips = _api_ips()
    assert ips, "no keyconnect-api address"
    api = re.compile(r"(?<![\d.])(?:" + "|".join(re.escape(ip) for ip in ips) + r"):\d+ - ")
    seen = [line for line in logs(since, "litellm", "litellm-b").splitlines() if not api.search(line)]
    return [p for m, p in MANAGEMENT if any(f'"{m} {p}' in line for line in seen)]


def test_management_paths_reach_litellm_only_on_the_gateway_host(kc, master_key):
    """X130 (5.72): main host + master key: all blocked, LiteLLM receives none; gateway host + admin session:
    the KeyConnect-owned writes get 403 from the gate, the others reach LiteLLM (sent without credentials, so LiteLLM
    itself refuses and nothing changes)."""
    since = time.time() - 1
    for m, path in MANAGEMENT:
        r = httpx.request(m, f"{PROXY}{path}", headers={"Authorization": f"Bearer {master_key}"}, json={})
        assert r.status_code == 404, path
    assert _reached(since) == []
    b, _uid = gate_signed_in(kc)
    since = time.time() - 1
    for m, path in MANAGEMENT:
        r = b.go(m, f"{GW}{path}", json={})
        assert r.status_code != 302 and "seats are full" not in r.text, path  # the admin is signed in
        assert (m, path) not in OWNED or r.status_code == 403, (path, r.status_code)
    passed = [path for m, path in MANAGEMENT if (m, path) not in OWNED]
    assert wait_until(lambda: len(_reached(since)) >= len(passed), 10), _reached(since)
    assert _reached(since) == passed


def _up(url: str) -> bool:
    try:
        return httpx.get(url).status_code == 200
    except httpx.TransportError:
        return False


def test_break_glass_master_key_only_inside_the_container_network(stack):
    """X129 (5.71): Keycloak down: master key on public `gateway.` refused and never reaches LiteLLM; the live
    LiteLLM refuses it even from inside the network (disable_env_credential_login); the break-glass instance
    (docs/deploy.md section 8: the image's keyconnect-breakglass.yaml, loopback only) signs in."""
    form = {"username": "admin", "password": stack["LITELLM_MASTER_KEY"]}
    with socket.socket() as sock:  # a free loopback port for the break-glass instance
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    glass = [
        "run",
        "--rm",
        "-d",
        "--no-deps",
        "--name",
        f"kc-breakglass-{port}",
        "-p",
        f"127.0.0.1:{port}:4000",
        "litellm",
        "--port",
        "4000",
        "--num_workers",
        "1",
        "--config",
        "/app/keyconnect-breakglass.yaml",
    ]
    subprocess.run([*COMPOSE, "stop", "keycloak"], cwd=ROOT, check=True, capture_output=True)
    try:
        since = time.time() - 1
        r = HostBrowser().go("POST", f"{GW}/login", data=form)
        assert r.status_code == 403 and "token" not in r.cookies
        assert "POST /login " not in logs(since, "litellm", "litellm-b")
        r = httpx.post(f"{LITELLM['a']}/login", data=form)
        assert r.status_code not in (302, 303) and not r.cookies.get("token"), r.text[:300]
        subprocess.run([*COMPOSE, *glass], cwd=ROOT, check=True, capture_output=True)
        url = f"http://127.0.0.1:{port}"
        assert wait_until(lambda: _up(f"{url}/health/liveliness"), 180)
        r = httpx.post(f"{url}/login", data=form)
        assert r.status_code in (302, 303) and "login=success" in r.headers["location"], r.text[:300]
        assert r.cookies.get("token")
    finally:
        subprocess.run(["docker", "rm", "-f", f"kc-breakglass-{port}"], check=False, capture_output=True)
        subprocess.run([*COMPOSE, "up", "-d", "--wait", "keycloak"], cwd=ROOT, check=True, capture_output=True)
        drop_default_user(stack)  # the master-key login created it; it would hold an admin seat
