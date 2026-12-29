"""L1: providers shared with all groups (change group-admins-and-admin-plugin D18, task 8.2; subscription-accounts
"Realm admin connects a provider shared with all groups", "Subscription logins are not shared with all groups",
"Shared providers are last in the order and capped per group", "Shared provider keys stay secret").

A realm admin connects a pay-per-token API key as one deployment with no owner and no group. keyconnect-api lists it
explicitly in each live group's redis-kc account set with that group's cap (never a wildcard); group admins and
members cannot change it (403)."""

import httpx
import pytest
from kc_people import person
from keyconnect_api.accounts import groupaccounts, logins, service, shared, store
from keyconnect_api.accounts.scope import Actor
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, app_principal, web_csrf, web_principal
from keyconnect_api.db.models import Account, AuditEvent, Group
from keyconnect_api.errors import KeyConnectError
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

ROOT = Actor("root", is_admin=True, source="LiteLLM plugin")
BEN_GA = Actor("ben", group_admin_of="g-platform", source="web (group admin)")
PRIYA = Actor("priya")
KEY = "sk-company-1"  # last 4: "ny-1"


@pytest.fixture(autouse=True)
async def root(deps):
    async with deps.sessions() as s, s.begin():
        await person(s, "root", "g-data", admin=True)


async def _connect(deps, who=ROOT, provider="deepseek", key=KEY, budget=200, cap=None, label=None, terms=False):
    return await shared.connect(deps, who, provider, {"api_key": key}, budget, cap, label, terms)


async def _caps(deps, aid) -> dict[str, str]:
    return await deps.redis.hgetall(keys.shared_caps(account_id=str(aid)))


async def test_realm_admin_connects_a_shared_key(deps, fake_litellm):
    """Scenario "Company DeepSeek key for everyone": one deployment, no owner, listed in every group with an even
    share; the key appears in no response, audit row or deployment info."""
    a = await _connect(deps)
    async with deps.sessions() as s:
        a = await s.get(Account, a.id)
        assert (a.owner_id, a.group_id, a.managed_by, a.shared_all, a.weekly_budget_usd, a.key_end) == (
            None,
            None,
            "root",
            True,
            200,
            "ny-1",
        )
        audit = (await s.execute(select(AuditEvent).where(AuditEvent.action == "account.connect"))).scalar_one()
    assert (audit.actor, audit.source, audit.after["shared_all"]) == ("root", "LiteLLM plugin", True)
    assert KEY not in str(audit.after)
    info = fake_litellm.deployments[a.deployment_id]["model_info"]
    assert (info["kc_owner"], info["kc_group"], info["kc_shared_all"]) == ("", "", True)
    assert "kc_managed" not in info and KEY not in str(info)
    h = await deps.redis.hgetall(keys.account(account_id=str(a.id)))
    assert (h["owner"], h["group"], h["shared_all"]) == ("", "", "1")
    assert await _caps(deps, a.id) == {"g-platform": "50", "g-data": "50"}
    for g in ("g-platform", "g-data"):
        assert str(a.id) in await deps.redis.smembers(keys.group_accounts(group_id=g))


async def test_a_sign_in_is_not_a_key(deps):
    """A sign-in provider goes through `start_login` (D30), never through a pasted key."""
    with pytest.raises(KeyConnectError) as e:
        await _connect(deps, provider="claude", terms=True)
    assert e.value.status == 400 and "signing in" in str(e.value)


async def test_a_plan_key_needs_the_terms_and_has_no_budget(deps):
    """Z.ai GLM: a pasted key of a personal plan. Capped by its limit windows, so no weekly budget."""
    with pytest.raises(KeyConnectError) as e:
        await _connect(deps, provider="zai_glm", budget=None)
    assert e.value.status == 400 and "terms" in str(e.value)
    a = await _connect(deps, provider="zai_glm", budget=None, terms=True)
    assert (a.plan, a.weekly_budget_usd, a.shared_all) == ("subscription_window", None, True)
    async with deps.sessions() as s:
        row = (await s.execute(select(AuditEvent).where(AuditEvent.action == "account.connect"))).scalar_one()
    assert row.after["terms_confirmed"] and row.actor == "root"


async def test_only_realm_admins_connect(deps):
    for who in (BEN_GA, PRIYA):
        with pytest.raises(KeyConnectError) as e:
            await _connect(deps, who=who)
        assert e.value.status == 403
    async with deps.sessions() as s:
        assert (await s.execute(select(Account))).scalars().all() == []


async def test_group_admin_tries_to_pause_it(deps):
    """Scenario "Group admin tries to pause it": 403 and the account stays active; a member cannot rename it."""
    a = await _connect(deps)
    for who in (BEN_GA, PRIYA):
        with pytest.raises(KeyConnectError) as e:
            await groupaccounts.update(deps, who, a.id, paused=True)
        assert e.value.status == 403
    async with deps.sessions() as s:
        assert (await s.get(Account, a.id)).status == "active"


async def test_caps_per_group(deps):
    """Default even split; a connect-time cap for every group (`*`); one group's own cap; validation."""
    a = await _connect(deps, cap=100)
    assert await _caps(deps, a.id) == {"g-platform": "100", "g-data": "100"}
    await shared.set_caps(deps.sessions, deps.redis, ROOT, a.id, {"g-data": 10})
    assert await _caps(deps, a.id) == {"g-platform": "100", "g-data": "10"}
    await shared.set_caps(deps.sessions, deps.redis, ROOT, a.id, {"g-data": None, "*": None})  # back to the even split
    assert await _caps(deps, a.id) == {"g-platform": "50", "g-data": "50"}
    for bad in ({"g-data": 101}, {"g-data": -1}, {"g-data": 2.5}, {"g-gone": 10}):
        with pytest.raises(KeyConnectError) as e:
            await shared.set_caps(deps.sessions, deps.redis, ROOT, a.id, bad)
        assert e.value.status in (400, 404)
    with pytest.raises(KeyConnectError) as e:
        await shared.set_caps(deps.sessions, deps.redis, BEN_GA, a.id, {"g-platform": 100})
    assert e.value.status == 403
    async with deps.sessions() as s:
        rows = (await s.execute(select(AuditEvent).where(AuditEvent.action == "account.shared_caps"))).scalars().all()
    assert len(rows) == 2 and rows[0].after == {"caps": {"*": 100, "g-data": 10}}


async def test_new_and_deleted_groups_follow(deps):
    """Explicit per-group list: a new group is listed with the new even split, a deleted one is dropped."""
    a = await _connect(deps)
    async with deps.sessions() as s, s.begin():
        s.add(Group(id="g-research", name="research"))
        s.add(Group(id="g-design", name="design"))
    async with deps.sessions() as s:
        await shared.mirror_caps(s, deps.redis)
    assert await _caps(deps, a.id) == {g: "25" for g in ("g-platform", "g-data", "g-research", "g-design")}
    async with deps.sessions() as s, s.begin():
        g = await s.get(Group, "g-design")
        from datetime import UTC, datetime

        g.deleted_at = datetime.now(UTC)
    async with deps.sessions() as s:
        await shared.mirror_caps(s, deps.redis)
    caps = await _caps(deps, a.id)
    assert set(caps) == {"g-platform", "g-data", "g-research"} and caps["g-data"] == "33.33"
    assert str(a.id) not in await deps.redis.smembers(keys.group_accounts(group_id="g-design"))


async def test_disconnected_shared_key_leaves_every_group(deps):
    a = await _connect(deps)
    async with deps.sessions() as s:
        row = await s.get(Account, a.id)
        row.status = "disconnected"
        await store.mirror(deps.redis, row, None)
    for g in ("g-platform", "g-data"):
        assert str(a.id) not in await deps.redis.smembers(keys.group_accounts(group_id=g))
    assert await _caps(deps, a.id) == {}


async def test_same_key_twice_is_refused(deps):
    await _connect(deps)
    with pytest.raises(KeyConnectError) as e:
        await _connect(deps)
    assert e.value.status == 409


async def test_shared_provider_name(deps):
    """The dialog's Name: empty = "<Provider> (shared)" (numbered when taken), else the chosen name; the same rules
    as other account names (1-40 characters, unique regardless of case, the same message)."""
    a = await _connect(deps, label=None)
    b = await _connect(deps, key="sk-company-2", label="  ")
    c = await _connect(deps, key="sk-company-3", label=" Company DeepSeek key ")
    assert (a.label, b.label, c.label) == ("DeepSeek (shared)", "DeepSeek (shared) 2", "Company DeepSeek key")
    with pytest.raises(KeyConnectError) as e:
        await _connect(deps, key="sk-company-4", label="company deepseek KEY")
    assert (e.value.status, e.value.message) == (409, "You already have an account named 'Company DeepSeek key'.")
    with pytest.raises(KeyConnectError) as e:
        await _connect(deps, key="sk-company-5", label="x" * 41)
    assert (e.value.status, e.value.message) == (400, "Enter a name of 1 to 40 characters.")
    async with deps.sessions() as s:
        assert len((await s.execute(select(Account))).scalars().all()) == 3


async def test_shared_key_needs_a_weekly_budget(deps):
    with pytest.raises(KeyConnectError) as e:
        await _connect(deps, budget=None)
    assert e.value.status == 400


@pytest.fixture
async def web(deps):
    service.set_deps(deps)
    app = create_app()
    who = {"p": Principal("priya", "g-platform", "one", False, "app")}
    app.dependency_overrides[app_principal] = lambda: who["p"]
    app.dependency_overrides[web_principal] = lambda: who["p"]
    app.dependency_overrides[web_csrf] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
        c.who = who  # type: ignore[attr-defined]
        yield c
    service.set_deps(None)


async def test_shown_in_each_groups_account_list(deps, web):
    """It shows as "Shared with all groups" in each group's account list; members cannot change it."""
    a = await _connect(deps)
    row = next(x for x in (await web.get("/api/web/accounts")).json() if x["id"] == str(a.id))
    assert row["shared_all"] is True and row["owner"] is None and row["managed_by"] is None
    assert KEY not in str(row)
    assert (await web.patch(f"/api/app/accounts/{a.id}", json={"label": "Mine"})).status_code == 403
    assert (await web.delete(f"/api/app/accounts/{a.id}")).status_code == 403


async def test_connect_api_key_refuses_shared_for_another_group_shape(deps):
    """`for_group` and `shared_all` are exclusive."""
    with pytest.raises(KeyConnectError):
        await logins.connect_api_key(
            deps, ROOT, "", "deepseek", {"api_key": KEY}, 200, None, for_group="g-data", shared_all=True
        )


async def test_realm_admin_disconnects_it(deps, fake_litellm):
    from keyconnect_api.accounts import disconnect

    a = await _connect(deps)
    with pytest.raises(KeyConnectError) as e:
        await disconnect.disconnect(deps, BEN_GA, a.id)
    assert e.value.status == 403
    await disconnect.disconnect(deps, ROOT, a.id)
    async with deps.sessions() as s:
        assert (await s.get(Account, a.id)).status == "disconnected"
    for g in ("g-platform", "g-data"):
        assert str(a.id) not in await deps.redis.smembers(keys.group_accounts(group_id=g))
    assert a.deployment_id not in fake_litellm.deployments
