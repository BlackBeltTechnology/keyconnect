"""L1: the group account browser routes (group-administration "Group account browser routes", "Group accounts page for
group admins"; subscription-accounts "Group accounts managed by admins", "Group account login from the web client",
"Subscription logins as group accounts carry the provider-terms risk"; task 9.10). Every route checks the group-admin
scope first (home group admin only, realm admins use the plugin), then calls `accounts.groupaccounts`; changes are
audited with source "web (group admin)"; a refused attempt on another group's account is a refused audit row."""

import base64
import uuid

import httpx
import pytest
from kc_people import person
from keyconnect_api import settings as settings_mod
from keyconnect_api.accounts import logins, service
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, web_csrf, web_principal
from keyconnect_api.db.models import Account, AuditEvent, Role
from keyconnect_api.security import runtime
from keyconnect_api.security.oidc import OIDC
from sqlalchemy import select

SOURCE = "web (group admin)"
BEN_GA = Principal("ben", "g-platform", "one", False, "web", group_admin_of="g-platform")
KENJI_GA = Principal("kenji", "g-platform", "one", False, "web", group_admin_of="g-platform")
PRIYA = Principal("priya", "g-platform", "one", False, "web")
ANA_GA = Principal("ana", "g-data", "one", False, "web", group_admin_of="g-data")
ROOT = Principal("root", "g-data", "one", True, "web")  # realm admin, not a group admin: uses the plugin
ENV = {
    "KEYCONNECT_DOMAIN": "kc.test",
    "KEYCONNECT_TEST_CLOCK": "1",
    "KEYCONNECT_SESSION_SECRET": "session-secret",
    "KEYCONNECT_ENCRYPTION_KEY": "k1:" + base64.b64encode(b"\x01" * 32).decode(),
}
KEY = {"provider_id": "deepseek", "api_key": "sk-team-1", "weekly_budget_usd": 40, "label": "Team DeepSeek key"}


@pytest.fixture
async def api(deps, monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    s = settings_mod.load()
    runtime.set_runtime(runtime.Runtime(s, deps.redis, OIDC(s), deps.sessions))
    async with deps.sessions() as db, db.begin():
        await person(db, "kenji", "g-platform", group_admin=True)
        await person(db, "root", "g-data", admin=True)
    async with deps.sessions() as db, db.begin():
        db.add(Role(user_id="ben", role="keyconnect-group-admin", group_id="g-platform", granted_by="test"))
        db.add(Role(user_id="ana", role="keyconnect-group-admin", group_id="g-data", granted_by="test"))
    service.set_deps(deps)
    app = create_app(web_dist="/nonexistent")
    who = {"p": BEN_GA}
    app.dependency_overrides[web_principal] = lambda: who["p"]
    app.dependency_overrides[web_csrf] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://kc.test") as c:
        c.who = who  # type: ignore[attr-defined]
        yield c
    service.set_deps(None)
    runtime.set_runtime(None)


def _as(api, p):
    api.who["p"] = p
    return api


async def _connect(api, who=BEN_GA, **body):
    return await _as(api, who).post("/api/web/group/accounts", json={**KEY, **body})


async def _refused(deps, action: str) -> list[AuditEvent]:
    async with deps.sessions() as s:
        rows = (await s.execute(select(AuditEvent).where(AuditEvent.action == action))).scalars().all()
    return [r for r in rows if (r.after or {}).get("outcome") == "refused"]


async def test_connect_list_patch_delete(api, deps, fake_litellm):
    """Group admin connects a team key: listed with "Managed by", limit 100%; rename, limit, pause and resume save on
    their own and are audited with source "web (group admin)"; disconnect removes it."""
    r = await _connect(api)
    assert r.status_code == 201, r.text
    row = r.json()
    aid = row["id"]
    assert (row["label"], row["limit_pct"], row["managed_by"]["user_id"], row["status"]) == (
        "Team DeepSeek key",
        100,
        "ben",
        "active",
    )
    assert "sk-team-1" not in r.text and "provider_email" not in row
    listed = (await _as(api, KENJI_GA).get("/api/web/group/accounts")).json()
    assert [a["id"] for a in listed] == [aid]
    p = await api.patch(f"/api/web/group/accounts/{aid}", json={"label": "Builds", "limit_pct": 60})
    assert p.status_code == 200 and (p.json()["label"], p.json()["limit_pct"]) == ("Builds", 60)
    assert (await api.patch(f"/api/web/group/accounts/{aid}", json={"paused": True})).json()["status"] == "paused"
    assert (await api.patch(f"/api/web/group/accounts/{aid}", json={"paused": False})).json()["status"] == "active"
    assert (await api.patch(f"/api/web/group/accounts/{aid}", json={"limit_pct": 73})).status_code == 400
    assert (await api.patch(f"/api/web/group/accounts/{aid}", json={})).status_code == 400
    async with deps.sessions() as s:
        rows = (await s.execute(select(AuditEvent).where(AuditEvent.object_id == aid))).scalars().all()
    acts = {(e.action, e.actor) for e in rows if e.source == SOURCE}
    assert {("account.connect", "ben"), ("account.limit", "kenji"), ("account.pause", "kenji")} <= acts
    assert ("account.resume", "kenji") in acts
    assert (await api.delete(f"/api/web/group/accounts/{aid}")).status_code == 204
    assert (await api.get("/api/web/group/accounts")).json() == []


async def test_scope_member_other_group_realm_admin(api, deps):
    """A member and the admin of another group get 403 on every route; nothing changes; refusals are audited.
    The realm admin works in the plugin: 403 here unless they are the group's admin."""
    aid = (await _connect(api)).json()["id"]
    for who in (PRIYA, ROOT):  # not a group admin
        _as(api, who)
        assert (await api.get("/api/web/group/accounts")).status_code == 403
        assert (await api.get("/api/web/group/providers")).status_code == 403
        assert (await api.post("/api/web/group/accounts", json=KEY)).status_code == 403
    for who in (PRIYA, ANA_GA, ROOT):  # Ana: admin of data, the account is platform's
        _as(api, who)
        assert (await api.patch(f"/api/web/group/accounts/{aid}", json={"label": "Mine"})).status_code == 403
        assert (await api.patch(f"/api/web/group/accounts/{aid}", json={"paused": True})).status_code == 403
        assert (await api.delete(f"/api/web/group/accounts/{aid}")).status_code == 403
        assert (await api.post(f"/api/web/group/accounts/{aid}/relogin")).status_code == 403
    assert [a["id"] for a in (await _as(api, ANA_GA).get("/api/web/group/accounts")).json()] == []
    # naming another group in the body or query: 403
    assert (await _connect(api, group_id="g-data")).status_code == 403
    assert (await _as(api, BEN_GA).get("/api/web/group/accounts", params={"group_id": "g-data"})).status_code == 403
    async with deps.sessions() as s:
        a = await s.get(Account, uuid.UUID(aid))
        assert (a.label, a.status) == ("Team DeepSeek key", "active")
    # Ana (admin of data) on a platform account: refused row names the account's group
    refused = await _refused(deps, "group.account.update")
    assert any(e.actor == "ana" and e.group_id == "g-platform" for e in refused)


async def test_ana_patches_another_groups_account(api, deps):
    """Spec scenario "Group account of another group": PATCH on data's group account answers 403, unchanged."""
    _as(api, ANA_GA)
    aid = (await api.post("/api/web/group/accounts", json={**KEY, "label": "Data key"})).json()["id"]
    r = await _as(api, BEN_GA).patch(f"/api/web/group/accounts/{aid}", json={"limit_pct": 50})
    assert r.status_code == 403
    async with deps.sessions() as s:
        assert (await s.get(Account, uuid.UUID(aid))).limit_pct == 100


async def test_personal_account_is_not_found(api, deps):
    mine = await logins.connect_api_key(deps, "priya", "g-platform", "deepseek", {"api_key": "sk-p"}, 40, None)
    _as(api, BEN_GA)
    assert (await api.patch(f"/api/web/group/accounts/{mine.id}", json={"label": "x"})).status_code == 404
    assert (await api.delete(f"/api/web/group/accounts/{mine.id}")).status_code == 404
    assert (await api.get("/api/web/group/accounts")).json() == []


async def test_providers_list(api):
    """The Connect dialog's choices: subscription logins say how they sign in from the browser."""
    r = await _as(api, BEN_GA).get("/api/web/group/providers")
    assert r.status_code == 200
    by = {p["id"]: p for p in r.json()}
    assert (by["claude"]["subscription"], by["claude"]["sign_in"]) == (True, "paste")
    assert (by["copilot"]["subscription"], by["copilot"]["sign_in"]) == (True, "device")
    assert by["chatgpt"]["sign_in"] == "device"  # browser login with a device-code fallback
    assert (by["deepseek"]["subscription"], by["deepseek"]["sign_in"]) == (False, "api_key")
    assert any(f["name"] == "api_key" for f in by["deepseek"]["fields"])
    assert (await _as(api, PRIYA).get("/api/web/group/providers")).status_code == 403


async def test_subscription_login_paste_the_address(api, deps, fake_oauth):
    """Claude login in the web client: terms confirmed first (400 without), the authorize link, then the pasted
    address connects the account for the group. The login stays bound to the admin who started it."""
    body = {"provider_id": "claude", "label": "Team Claude"}
    r = await _as(api, BEN_GA).post("/api/web/group/logins", json=body)
    assert r.status_code == 400  # provider-terms warning not confirmed
    r = await api.post("/api/web/group/logins", json={**body, "terms_confirmed": True})
    assert r.status_code == 201, r.text
    st = r.json()
    assert st["kind"] == "paste" and st["authorize_url"].startswith("https://") and st["user_code"] is None
    assert (await _as(api, KENJI_GA).get(f"/api/web/group/logins/{st['login_id']}")).status_code == 404
    _as(api, BEN_GA)
    assert (await api.get(f"/api/web/group/logins/{st['login_id']}")).json()["status"] == "pending"
    url = fake_oauth.approve(st["authorize_url"], "team-1")
    done = await api.post(f"/api/web/group/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    assert done.status_code == 200 and done.json()["status"] == "done"
    listed = (await api.get("/api/web/group/accounts")).json()
    assert [(a["label"], a["managed_by"]["user_id"]) for a in listed] == [("Team Claude", "ben")]
    # API-key providers do not start a login; members cannot
    assert (await api.post("/api/web/group/logins", json={"provider_id": "deepseek"})).status_code == 400
    assert (
        await _as(api, PRIYA).post("/api/web/group/logins", json={**body, "terms_confirmed": True})
    ).status_code == 403


async def test_device_code_login_and_relogin(api, deps, monkeypatch):
    """Copilot connects with a device code; "Sign in again" by any admin of the group, first (the list puts it
    first); another group's admin: 403."""
    spawned: list[uuid.UUID] = []
    monkeypatch.setattr(logins, "spawn_device_poller", lambda d, lid: spawned.append(lid))
    r = await _as(api, BEN_GA).post(
        "/api/web/group/logins", json={"provider_id": "copilot", "label": "Team Copilot", "terms_confirmed": True}
    )
    assert r.status_code == 201, r.text
    st = r.json()
    assert (
        st["kind"] == "device" and st["user_code"] and st["verification_uri"] and spawned == [uuid.UUID(st["login_id"])]
    )
    # a needs-sign-in Claude group account: listed first, any group admin signs it in again
    aid = uuid.uuid4()
    async with deps.sessions() as s, s.begin():
        s.add(
            Account(
                id=aid,
                owner_id=None,
                group_id="g-platform",
                managed_by="ben",
                provider_id="claude",
                provider_version=1,
                family="anthropic",
                plan="subscription_window",
                label="Team Claude",
                provider_account_id="team-x",
                status="needs_login",
                deployment_id="dep-x",
                sharing_enabled=True,
                limit_pct=100,
            )
        )
    await _connect(api)
    assert (await api.get("/api/web/group/accounts")).json()[0]["label"] == "Team Claude"
    assert (await _as(api, ANA_GA).post(f"/api/web/group/accounts/{aid}/relogin")).status_code == 403
    r = await _as(api, KENJI_GA).post(f"/api/web/group/accounts/{aid}/relogin")
    assert r.status_code == 201 and r.json()["kind"] == "paste"
    assert (await api.get(f"/api/web/group/logins/{r.json()['login_id']}")).json()["status"] == "pending"


async def test_write_rate_limit(api, monkeypatch):
    """Writes count against the group admin's `ga_write` bucket."""
    seen: list[str] = []

    async def hit(rt, bucket, subject):
        seen.append(bucket)

    from keyconnect_api.security import ratelimit

    monkeypatch.setattr(ratelimit, "hit", hit)
    aid = (await _connect(api)).json()["id"]
    await api.patch(f"/api/web/group/accounts/{aid}", json={"label": "B"})
    await api.delete(f"/api/web/group/accounts/{aid}")
    assert seen == ["ga_write", "ga_write", "ga_write"]


def test_login_links_are_https_only():
    """Security review 3.3: the page renders these as links, so only https addresses leave the server."""
    from keyconnect_api.routes.web import groupaccounts as routes

    lid = uuid.uuid4()
    bad = logins.Started(lid, "device", None, None, None, "javascript:alert(1)", "ABCD-EFGH", 5, 900)
    assert routes._login(bad).verification_uri is None and routes._login(bad).user_code == "ABCD-EFGH"
    bad = logins.Started(lid, "browser", "http://claude.ai/oauth/authorize?x=1")
    assert routes._login(bad).authorize_url is None
    ok = logins.Started(lid, "browser", "https://claude.ai/oauth/authorize?x=1")
    assert routes._login(ok).authorize_url == "https://claude.ai/oauth/authorize?x=1"
