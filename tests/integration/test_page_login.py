# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""L2 (change group-admins-and-admin-plugin D32, task 8.22): a provider sign-in started on the web client's group
Accounts page and finished by the desktop app's real Rust core (`l2_driver page_login`): the `keyconnect://signin` link
of the server, the loopback listener on the provider's port, the redirect posted to the server the app is signed in to.
Accounts overlay (fake OAuth provider)."""

import json
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import kcmembership as members
import pytest
from desktop_kit import CaptureProxy, Driver, build_driver, sign_in
from test_accounts_logins import fo  # noqa: F401  (fixture)
from test_sharing_api import people
from test_sync_events import admin_client, new_group
from test_websec_bff import Browser


@pytest.fixture(scope="module")
def team(stack):
    build_driver()
    kc = admin_client(stack)
    ana, eve = people(kc, new_group(kc, "page"), "Ana", "Eve")
    for p in (ana, eve):  # one group admin role per person; both run the group
        members.grant(p.id, members.GROUP_ADMIN)
    return ana, eve


class Side:
    """One person: their browser on the website and their desktop app on the same server."""

    def __init__(self, p):
        self.web, self.server, self.app = Browser(), CaptureProxy(), Driver()
        self.web.sign_in(p.username, p.password)
        assert sign_in(self.app, self.server, (p.id, p.username, p.password))["answer"] == {"ok": True}

    def start(self, label: str) -> dict:
        body = {"provider_id": "claude", "label": label, "terms_confirmed": True}
        r = self.web.post("/api/web/group/logins", json=body, headers={"X-CSRF-Token": self.web.csrf()})
        assert r.status_code == 201, r.text
        return r.json()

    def status(self, st: dict) -> dict:
        return self.web.get(f"/api/web/group/logins/{st['login_id']}").json()

    def cancel(self, st: dict) -> None:
        path = f"/api/web/group/logins/{st['login_id']}"
        assert self.web.request("DELETE", path, headers={"X-CSRF-Token": self.web.csrf()}).status_code == 204

    def link(self, st: dict) -> dict:
        # the slot has no TLS: the app takes https servers only, `via` names the origin it is signed in to
        url = f"keyconnect://signin?server=https%3A%2F%2Fkc.example.com&login={st['login_id']}"
        return {"url": url, "via": self.server.origin}

    def close(self) -> None:
        self.app.close()
        self.server.down()


@pytest.fixture
def ana(team, fo):
    fo.post("/_control/reset")
    s = Side(team[0])
    yield s
    s.close()


@pytest.fixture
def eve(team):
    s = Side(team[1])
    yield s
    s.close()


def _approve(fo, url: str) -> str:
    body = {"authorize_url": url, "account": f"acct-{uuid.uuid4().hex[:6]}"}
    return fo.post("/_control/approve", json=body).json()["redirect_url"]


def test_the_app_finishes_the_pages_sign_in(ana, fo):
    label = f"Team Claude {uuid.uuid4().hex[:4]}"
    st = ana.start(label)
    q = parse_qs(urlsplit(st["app_url"]).query)
    public = httpx.get(f"{ana.server.origin}/api/public/config").json()["issuer"].split("/auth/")[0]
    assert q == {"server": [public], "login": [st["login_id"]]}  # the configured address and the id, nothing else
    ana.app.start("page_login", **ana.link(st))
    url = ana.app.event()["url"]
    assert url == st["authorize_url"]
    page = httpx.get(_approve(fo, url), timeout=30)  # the browser ends on the app's listener
    assert page.status_code == 200 and f"Connected as &#39;{label}&#39;" in page.text
    assert ana.app.answer(timeout=60)["body"]["status"] == "done"
    seen = ana.status(st)
    assert (seen["status"], seen["account_label"]) == ("done", label)
    assert label in [a["label"] for a in ana.web.get("/api/web/group/accounts").json()]
    posted = [r for r in ana.server.requests if r["path"].endswith("/redirect")]
    assert len(posted) == 1 and "code=" in json.loads(posted[0]["body"])["redirect_url"]
    again = ana.app.send("page_login", **ana.link(st))  # single use
    assert (again["error"], again["status"]) == ("http", 409), again


def test_link_from_someone_else(ana, eve, fo):
    """Eve sends Ana the link of a sign-in Eve started: 403, no provider page, nothing connected."""
    st = eve.start("Eve's trap")
    r = ana.app.send("page_login", **ana.link(st))
    assert (r["error"], r["status"]) == ("http", 403), r
    assert "Someone else started" in r["message"]
    assert ana.app.events.empty()  # no provider page opened
    redirect = {"redirect_url": _approve(fo, st["authorize_url"])}
    forced = ana.app.send("call", method="POST", path=f"/api/app/logins/{st['login_id']}/redirect", body=redirect)
    assert forced["status"] == 404, forced
    assert eve.status(st)["status"] == "pending"
    eve.cancel(st)


def test_link_to_another_server_sends_nothing(ana):
    st = ana.start("Elsewhere")
    before = len(ana.server.requests)
    assert ana.app.send("page_login", url=ana.link(st)["url"]) == {"error": "other_server"}
    assert len(ana.server.requests) == before
    ana.cancel(st)


def test_cancelled_on_the_page_connects_nothing(ana, fo):
    """Cancel in the dialog while the provider's page is open: the late redirect is refused."""
    st = ana.start("Too late")
    ana.app.start("page_login", **ana.link(st))
    url = ana.app.event()["url"]
    ana.cancel(st)
    page = httpx.get(_approve(fo, url), timeout=30)
    assert "no longer open" in page.text
    assert ana.app.answer(timeout=60)["status"] == 409
    assert ana.status(st)["status"] == "cancelled"
