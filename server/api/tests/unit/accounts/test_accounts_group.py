"""L1: group accounts (change group-admins-and-admin-plugin D24, task 9.9; subscription-accounts "Group accounts managed
by admins", "Admins sign group accounts in again"). A group admin connects an account for their own group, a realm admin
for any group; it has no owner, `managed_by` names who connected it, it starts shared at 100% and is used only
through the group's spare tokens. Only that group's admins and realm admins change it (403 otherwise)."""

import uuid

import httpx
import pytest
from kc_people import person
from keyconnect_api.accounts import refresh, service, store
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, app_principal, web_csrf, web_principal
from keyconnect_api.db.models import Account, AppEventRow, AuditEvent, Role
from keyconnect_plugin.events import AppEventType
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

BEN_GA = Principal("ben", "g-platform", "one", False, "app", group_admin_of="g-platform")
KENJI_GA = Principal("kenji", "g-platform", "one", False, "app", group_admin_of="g-platform")
PRIYA = Principal("priya", "g-platform", "one", False, "app")
ANA_GA = Principal("ana", "g-data", "one", False, "app", group_admin_of="g-data")
ROOT = Principal("root", "g-data", "one", True, "app")  # realm admin
KEY = {"provider_id": "deepseek", "api_key": "sk-team-1", "weekly_budget_usd": 40}


@pytest.fixture
async def api(deps):
    async with deps.sessions() as s, s.begin():
        await person(s, "kenji", "g-platform", group_admin=True)
        await person(s, "root", "g-data", admin=True)
        await person(s, "ben2", "g-platform")
    async with deps.sessions() as s, s.begin():
        s.add(Role(user_id="ben", role="keyconnect-group-admin", group_id="g-platform", granted_by="test"))
        s.add(Role(user_id="ana", role="keyconnect-group-admin", group_id="g-data", granted_by="test"))
    service.set_deps(deps)
    app = create_app()
    who = {"p": BEN_GA}
    app.dependency_overrides[app_principal] = lambda: who["p"]
    app.dependency_overrides[web_principal] = lambda: who["p"]
    app.dependency_overrides[web_csrf] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
        c.who = who  # type: ignore[attr-defined]
        yield c
    service.set_deps(None)


async def _team_key(api, who=BEN_GA, group="g-platform", **body):
    api.who["p"] = who
    return await api.post("/api/app/accounts", json={**KEY, "for_group": group, **body})


async def test_group_admin_connects_a_team_key(api, deps, fake_litellm):
    """Group admin connects a team key: no owner, shared at 100%, only through the spare tokens, "Managed by"."""
    r = await _team_key(api)
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert r.json()["managed_by"] == {"user_id": "ben", "name": "Ben"} and "sk-team-1" not in r.text
    async with deps.sessions() as s:
        a = await s.get(Account, uuid.UUID(aid))
        assert (a.owner_id, a.group_id, a.managed_by, a.sharing_enabled, a.limit_pct) == (
            None,
            "g-platform",
            "ben",
            True,
            100,
        )
        audit = (await s.execute(select(AuditEvent).where(AuditEvent.action == "account.connect"))).scalar_one()
        assert (audit.actor, audit.group_id, audit.after["group_account"]) == ("ben", "g-platform", True)
    h = await deps.redis.hgetall(keys.account(account_id=aid))
    assert (h["owner"], h["group"], h["sharing"], h["limit_pct"]) == ("", "g-platform", "1", "100")
    info = fake_litellm.deployments[a.deployment_id]["model_info"]
    assert (info["kc_owner"], info["kc_group"], info["kc_managed"]) == ("", "g-platform", True)
    # nobody's own account: not in Ben's own list; in the group's list with "Managed by" for every member
    assert aid not in {x["id"] for x in (await api.get("/api/app/accounts")).json()}
    api.who["p"] = PRIYA
    row = next(x for x in (await api.get("/api/web/accounts")).json() if x["id"] == aid)
    assert row["owner"] is None and row["managed_by"] == {"user_id": "ben", "name": "Ben"}


async def test_connect_scope(api):
    """Another group's account: 403; a member: 403; a realm admin: any group."""
    assert (await _team_key(api, group="g-data")).status_code == 403
    assert (await _team_key(api, who=PRIYA)).status_code == 403
    assert (await _team_key(api, who=ANA_GA)).status_code == 403  # g-platform is not Ana's group
    r = await _team_key(api, who=ROOT, api_key="sk-team-2")
    assert r.status_code == 201 and r.json()["managed_by"]["user_id"] == "root"
    api.who["p"] = PRIYA
    login = {"provider_id": "claude", "for_group": "g-platform"}
    assert (await api.post("/api/app/logins", json=login)).status_code == 403
    api.who["p"] = BEN_GA
    assert (await api.post("/api/app/logins", json=login)).status_code == 201


async def test_change_scope_rename_disconnect(api, deps):
    """Member tries to change it: 403 and the name unchanged; another group's admin: 403; the group's admins can."""
    aid = (await _team_key(api)).json()["id"]
    for who in (PRIYA, ANA_GA):
        api.who["p"] = who
        assert (await api.patch(f"/api/app/accounts/{aid}", json={"label": "Mine"})).status_code == 403
        assert (await api.delete(f"/api/app/accounts/{aid}")).status_code == 403
    async with deps.sessions() as s:
        assert (await s.get(Account, uuid.UUID(aid))).label == "DeepSeek"
    api.who["p"] = KENJI_GA  # any admin of the group, not only the one who connected it
    r = await api.patch(f"/api/app/accounts/{aid}", json={"label": "Team key"})
    assert r.status_code == 200 and r.json()["label"] == "Team key"
    api.who["p"] = ROOT
    assert (await api.delete(f"/api/app/accounts/{aid}")).status_code == 204


async def _group_claude(deps) -> uuid.UUID:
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
                provider_account_id=f"team-{aid.hex[:6]}",
                status="needs_login",
                deployment_id=f"dep-{aid.hex[:8]}",
                sharing_enabled=True,
                limit_pct=100,
            )
        )
    return aid


async def test_sign_in_again_scope(api, deps):
    """Another group's admin and a member get 403 on "Sign in again"; any admin of the group may start it."""
    aid = await _group_claude(deps)
    body = {"provider_id": "claude", "account_id": str(aid)}
    for who in (PRIYA, ANA_GA):
        api.who["p"] = who
        assert (await api.post("/api/app/logins", json=body)).status_code == 403
    for who in (KENJI_GA, BEN_GA):
        api.who["p"] = who
        assert (await api.post("/api/app/logins", json=body)).status_code == 201


async def test_expiry_ladder_goes_to_every_admin_of_the_group(deps):
    """ "Team Claude needs to sign in again" goes to the group's admins (instead of an owner), not to members."""
    aid = await _group_claude(deps)
    async with deps.sessions() as s, s.begin():
        await person(s, "kenji", "g-platform", group_admin=True)
        s.add(Role(user_id="ben", role="keyconnect-group-admin", group_id="g-platform", granted_by="test"))
    async with deps.sessions() as s, s.begin():
        a = await store.load(s, aid)
        await refresh._notice(s, a, AppEventType.LOGIN_NEEDED, {"label": "Team Claude"}, f"exp:{aid}")
    async with deps.sessions() as s:
        rows = (
            await s.execute(select(AppEventRow.user_id).where(AppEventRow.type == AppEventType.LOGIN_NEEDED))
        ).scalars()
        assert sorted(rows) == ["ben", "kenji"]
