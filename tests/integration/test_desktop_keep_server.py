"""keep-server-on-sign-in L2 on the real Keycloak (tasks 3.1, 3.2). Keycloak 26.1+ (pinned 26.8) creates only an
offline session for a login that asks for `offline_access`, as the app does, so the app's own sign-in leaves no
browser session behind. A browser session exists when the user is signed in elsewhere, e.g. the web client; the
tests create one with a login without `offline_access`. With it, a plain app sign-in is one click as the same
person, and Add account (`fresh`, `prompt=login`, desktop-remember-servers) still gets the login form; the first
person's offline session stays (two accounts). The app's Sign out ends an attached browser session too (measured,
design.md risks).
`setup_done`/`onboarded` and kept local settings are Rust unit tests (client tests/keep_server.rs).
"""

import html
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx
import pytest
from desktop_kit import DESKTOP_CLIENT, CaptureProxy, Driver, Keycloak, build_driver
from kcstack import PROXY, wait_until


@pytest.fixture(scope="module")
def keycloak(stack) -> Keycloak:
    build_driver()
    return Keycloak(stack)


def capture() -> CaptureProxy:
    s = CaptureProxy()
    s.stubs[("GET", "/api/public/config")] = (
        200,
        {**httpx.get(f"{PROXY}/api/public/config").json(), "issuer": s.issuer},
    )
    return s


class Browser:
    """The system browser with its cookie jar (Keycloak's cookies are Secure; a browser sends them to localhost)."""

    def __init__(self):
        self.http = httpx.Client(timeout=30, follow_redirects=False)
        self.jar: dict[str, str] = {}

    def _req(self, method: str, url: str, **kw) -> httpx.Response:
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.jar.items())} if self.jar else {}
        r = self.http.request(method, url, headers=headers, **kw)
        for raw in r.headers.get_list("set-cookie"):
            name, _, rest = raw.partition("=")
            if re.search(r"(?i)max-age=0\b", raw):
                self.jar.pop(name, None)
            else:
                self.jar[name] = rest.split(";", 1)[0]
        return r

    def open(self, authorize_url: str) -> tuple[str, str]:
        """('form', action) when Keycloak asks for a login, ('loopback', url) when it signs in at once."""
        u = urlsplit(authorize_url)
        r = self._req("GET", f"{PROXY}{u.path}?{u.query}")
        while r.status_code in (302, 303):
            loc = urljoin(str(r.url), r.headers["location"])
            if urlsplit(loc).hostname in ("127.0.0.1", "localhost") and "/callback" in loc:
                return "loopback", loc
            r = self._req("GET", loc)
        self.page = r.text
        m = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', r.text) or re.search(
            r'action="([^"]*login-actions/authenticate[^"]*)"', r.text
        )
        assert m, r.text[:500]
        return "form", html.unescape(m.group(1))

    def different_account(self) -> str:
        """Click "Use a different account" on a sign-in page that names the signed-in person; returns the new form."""
        m = re.search(r'<a[^>]*id="reset-login"[^>]*href="([^"]+)"', self.page)
        assert m, "no 'Use a different account' link: the page did not name the signed-in person"
        r = self._req("GET", urljoin(PROXY, html.unescape(m.group(1))))
        while r.status_code in (302, 303):
            r = self._req("GET", urljoin(str(r.url), r.headers["location"]))
        self.page = r.text
        f = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', r.text)
        assert f, r.text[:500]
        return html.unescape(f.group(1))

    def log_in(self, action: str, username: str, password: str) -> str:
        r = self._req("POST", action, data={"username": username, "password": password, "credentialId": ""})
        assert r.status_code == 302, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))[-600:]
        return r.headers["location"]


def web_session(br: Browser, user: tuple[str, str, str]) -> None:
    """A browser session like the web client's: a login without `offline_access`."""
    q = urlencode(
        {
            "response_type": "code",
            "client_id": DESKTOP_CLIENT,
            "redirect_uri": "http://127.0.0.1:1/callback",
            "scope": "openid",
            "state": "web",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
        }
    )
    kind, action = br.open(f"{PROXY}/auth/realms/keyconnect/protocol/openid-connect/auth?{q}")
    assert kind == "form"
    br.log_in(action, user[1], user[2])


def start(d: Driver, server: CaptureProxy, fresh: bool) -> str:
    d.start(
        "sign_in", server=server.origin, issuer=server.issuer, client_id=DESKTOP_CLIENT, label="test-mac", fresh=fresh
    )
    return d.event()["url"]


def me(d: Driver) -> dict:
    r = d.send("call", method="GET", path="/api/app/me")
    assert r.get("ok"), r
    return r["body"]


def test_sign_in_again_after_sign_out(keycloak):
    """3.1: with a browser session (web client) the app's sign-in is one click and the same person. Sign out ends
    the attached browser session too (Keycloak 26.1+, design.md risks), so signing in again asks for the password,
    still for the same server, and leaves one offline session."""
    server, d, br, ben = capture(), Driver(), Browser(), keycloak.user("ben")
    try:
        web_session(br, ben)
        url = start(d, server, fresh=False)
        assert "prompt" not in parse_qs(urlsplit(url).query)
        kind, loopback = br.open(url)
        assert kind == "loopback", "Keycloak reuses the browser session"
        httpx.get(loopback, timeout=10)
        assert d.answer() == {"ok": True}
        assert me(d)["user_id"] == ben[0]
        assert d.send("sign_out")["ok"]
        assert wait_until(lambda: keycloak.offline_sessions(ben[0]) == [], timeout=20)

        kind, action = br.open(start(d, server, fresh=False))
        assert kind == "form", "the attached browser session ended with the app's session"
        httpx.get(br.log_in(action, ben[1], ben[2]), timeout=10)
        assert d.answer() == {"ok": True}
        assert me(d)["user_id"] == ben[0]
        assert len(keycloak.offline_sessions(ben[0])) == 1
    finally:
        d.close()
        server.down()


def test_add_account_asks_for_a_login_and_keeps_the_first_person(keycloak):
    """3.2 / desktop-remember-servers 5.1: Ben's browser session would sign Ben in again; Add account (`fresh`) shows
    the form, Priya signs in, Ben's offline session stays (a second account, not a replacement)."""
    server, d, br = capture(), Driver(), Browser()
    ben, priya = keycloak.user("ben"), keycloak.user("priya")
    try:
        web_session(br, ben)
        kind, loopback = br.open(start(d, server, fresh=False))
        assert kind == "loopback"
        httpx.get(loopback, timeout=10)
        assert d.answer() == {"ok": True}
        assert len(keycloak.offline_sessions(ben[0])) == 1

        url = start(d, server, fresh=True)
        assert parse_qs(urlsplit(url).query).get("prompt") == ["login"]
        kind, _ = br.open(url)
        assert kind == "form", "prompt=login must ask for an account although the browser is signed in as Ben"
        assert ben[1] in br.page and "Use a different account" in br.page
        httpx.get(br.log_in(br.different_account(), priya[1], priya[2]), timeout=10)
        assert d.answer() == {"ok": True}
        assert me(d)["user_id"] == priya[0]
        assert len(keycloak.offline_sessions(priya[0])) == 1
        assert not wait_until(lambda: keycloak.offline_sessions(ben[0]) == [], timeout=3)
        assert len(keycloak.offline_sessions(ben[0])) == 1
    finally:
        d.close()
        server.down()
