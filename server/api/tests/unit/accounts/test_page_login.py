"""L1: a sign-in started on a page and finished by the desktop app (change group-admins-and-admin-plugin D32, task
8.22; subscription-accounts "Browser sign-in through the desktop app", "A sign-in link is safe to open")."""

import base64
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from kc_people import person
from keyconnect_api import settings as settings_mod
from keyconnect_api.accounts import service, shared
from keyconnect_api.accounts.scope import Actor
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, app_principal, web_csrf, web_principal
from keyconnect_api.db.models import Account, Role
from keyconnect_api.security import runtime
from keyconnect_api.security.oidc import OIDC

BEN = Principal("ben", "g-platform", "one", False, "app", group_admin_of="g-platform")
EVE = Principal("priya", "g-platform", "one", False, "app")
ROOT = Principal("root", "g-data", "one", True, "app")


@pytest.fixture
async def api(deps, monkeypatch):
    env = {
        "KEYCONNECT_PUBLIC_URL": "https://kc.example.com",
        "KEYCONNECT_DOMAIN": "kc.example.com",
        "KEYCONNECT_SESSION_SECRET": "session-secret",
        "KEYCONNECT_ENCRYPTION_KEY": "k1:" + base64.b64encode(b"\x01" * 32).decode(),
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    s = settings_mod.load()
    runtime.set_runtime(runtime.Runtime(s, deps.redis, OIDC(s), deps.sessions))
    async with deps.sessions() as db, db.begin():
        await person(db, "root", "g-data", admin=True)
        db.add(Role(user_id="ben", role="keyconnect-group-admin", group_id="g-platform", granted_by="test"))
    service.set_deps(deps)
    app = create_app(web_dist="/nonexistent")
    who = {"app": BEN, "web": BEN}
    app.dependency_overrides[app_principal] = lambda: who["app"]
    app.dependency_overrides[web_principal] = lambda: who["web"]
    app.dependency_overrides[web_csrf] = lambda: None
    # another Host than the configured one: the link never follows the request
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://evil.test") as c:
        c.who = who  # type: ignore[attr-defined]
        yield c
    service.set_deps(None)
    runtime.set_runtime(None)


async def _start(api) -> dict:
    body = {"provider_id": "claude", "label": "Team Claude", "terms_confirmed": True}
    r = await api.post("/api/web/group/logins", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_link_names_the_configured_server_and_holds_no_secret(api):
    st = await _start(api)
    u = urlsplit(st["app_url"])
    assert (u.scheme, u.netloc) == ("keyconnect", "signin")
    assert parse_qs(u.query) == {"server": ["https://kc.example.com"], "login": [st["login_id"]]}


async def test_device_code_has_no_link(api):
    r = await api.post("/api/web/group/logins", json={"provider_id": "chatgpt", "terms_confirmed": True})
    assert r.json()["kind"] == "device" and r.json()["app_url"] is None


async def test_app_finishes_it_and_the_page_sees_done(api, fake_oauth, deps):
    st = await _start(api)
    p = await api.get(f"/api/app/logins/{st['login_id']}/page")
    assert p.status_code == 200, p.text
    p = p.json()
    assert (p["provider_name"], p["account_name"], p["sign_in_again"]) == ("Claude", "Team Claude", False)
    assert p["group_name"] == "platform" and p["authorize_url"] == st["authorize_url"]
    assert p["loopback_port"] == 53692 and p["redirect_path"] == "/callback" and p["kind"] == "browser"
    url = fake_oauth.approve(p["authorize_url"], "acct-team")
    r = await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    assert r.json()["status"] == "done", r.text
    seen = (await api.get(f"/api/web/group/logins/{st['login_id']}")).json()
    assert (seen["status"], seen["account_label"]) == ("done", "Team Claude")
    async with deps.sessions() as s:
        a = await s.get(Account, uuid.UUID(seen["account_id"]))
    assert (a.owner_id, a.group_id, a.managed_by) == (None, "g-platform", "ben")
    # single use: neither the link nor the redirect works again
    assert (await api.get(f"/api/app/logins/{st['login_id']}/page")).status_code == 409
    again = await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    assert again.status_code == 409


async def test_link_from_someone_else(api, fake_oauth):
    """Login CSRF: the app of another person gets no provider address and can't finish it."""
    st = await _start(api)
    api.who["app"] = EVE
    r = await api.get(f"/api/app/logins/{st['login_id']}/page")
    assert r.status_code == 403 and "https://" not in r.text and "Someone else started" in r.text
    url = fake_oauth.approve(st["authorize_url"], "acct-eve")
    r = await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    assert r.status_code == 404
    assert (await api.get(f"/api/web/group/logins/{st['login_id']}")).json()["status"] == "pending"


async def test_expired_cancelled_and_own_app_logins(api, deps):
    st = await _start(api)
    assert (await api.delete(f"/api/web/group/logins/{st['login_id']}")).status_code == 204
    assert (await api.get(f"/api/app/logins/{st['login_id']}/page")).status_code == 409
    own = (await api.post("/api/app/logins", json={"provider_id": "claude"})).json()
    assert (await api.get(f"/api/app/logins/{own['login_id']}/page")).status_code == 404
    assert (await api.get(f"/api/app/logins/{uuid.uuid4()}/page")).status_code == 404
    st = await _start(api)
    clock = deps.now
    object.__setattr__(deps, "now", lambda: clock() + 601)
    assert (await api.get(f"/api/app/logins/{st['login_id']}/page")).status_code == 409


async def test_role_lost_meanwhile(api, fake_oauth):
    """No longer a group admin: neither the link nor the redirect connects an account for the group."""
    st = await _start(api)
    api.who["app"] = Principal("ben", "g-platform", "one", False, "app")
    assert (await api.get(f"/api/app/logins/{st['login_id']}/page")).status_code == 403
    url = fake_oauth.approve(st["authorize_url"], "acct-x")
    r = await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    assert r.status_code == 403


async def test_shared_with_all_groups_and_again(api, fake_oauth, deps):
    root = Actor("root", is_admin=True, source="LiteLLM plugin")
    st = await shared.start_login(deps, root, "claude", terms_confirmed=True)
    api.who["app"] = ROOT
    p = (await api.get(f"/api/app/logins/{st.login_id}/page")).json()
    assert (p["account_name"], p["group_name"]) == ("Claude (shared)", None)
    url = fake_oauth.approve(st.authorize_url, "acct-co")
    done = (await api.post(f"/api/app/logins/{st.login_id}/redirect", json={"redirect_url": url})).json()
    assert done["status"] == "done"
    st = await shared.relogin(deps, root, uuid.UUID(done["account_id"]))
    p = (await api.get(f"/api/app/logins/{st.login_id}/page")).json()
    assert p["sign_in_again"] is True and p["group_name"] is None and p["account_name"] == "Claude (shared)"
