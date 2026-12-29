"""L1: sign-ins shared with all groups (change group-admins-and-admin-plugin D30, task 8.19; subscription-accounts
"Realm admin shares a sign-in with all groups", "Realm admins keep a shared sign-in working"). A realm admin confirms
the terms warning and signs in at the provider; the login serves every group within its cap; any realm admin signs it
in again; nobody else can start, finish or see it."""

import uuid

import pytest
from kc_people import person
from keyconnect_api.accounts import groupaccounts, logins, shared
from keyconnect_api.accounts.scope import Actor
from keyconnect_api.db.models import Account, AuditEvent, Role, User
from keyconnect_api.errors import KeyConnectError
from keyconnect_plugin.ledger import keys
from sqlalchemy import delete, select

ROOT = Actor("root", is_admin=True, source="LiteLLM plugin")
SUE = Actor("sue", is_admin=True, source="LiteLLM plugin")
BEN_GA = Actor("ben", group_admin_of="g-platform")


@pytest.fixture(autouse=True)
async def admins(deps):
    async with deps.sessions() as s, s.begin():
        await person(s, "root", "g-data", admin=True)
        await person(s, "sue", "g-platform", admin=True)


async def _start(deps, who=ROOT, provider="claude", terms=True, cap=None, label=None):
    return await shared.start_login(deps, who, provider, terms_confirmed=terms, group_cap_pct=cap, label=label)


async def _finish(deps, fake, st, who=ROOT, account="acct-co"):
    url = fake.approve(st.authorize_url, account)
    return await shared.login_redirect(deps, who, st.login_id, url)


async def _connect(deps, fake, **kw):
    out = await _finish(deps, fake, await _start(deps, **kw))
    assert out.status == "done", out
    async with deps.sessions() as s:
        a = await s.get(Account, out.account_id)
    assert a is not None
    return a


async def _refused(status, coro):
    with pytest.raises(KeyConnectError) as e:
        await coro
    assert e.value.status == status, e.value
    return str(e.value)


async def test_company_claude_for_everyone(deps, fake_oauth, fake_litellm):
    a = await _connect(deps, fake_oauth, label="Company Claude", cap=40)
    assert (a.owner_id, a.group_id, a.managed_by, a.shared_all, a.label) == (None, None, "root", True, "Company Claude")
    assert (a.plan, a.weekly_budget_usd, a.shared_caps) == ("subscription_window", None, {"*": 40})
    aid = str(a.id)
    assert await deps.redis.hgetall(keys.shared_caps(account_id=aid)) == {"g-platform": "40", "g-data": "40"}
    for g in ("g-platform", "g-data"):
        assert aid in await deps.redis.smembers(keys.group_accounts(group_id=g))
    info = fake_litellm.deployments[a.deployment_id]["model_info"]
    assert (info["kc_owner"], info["kc_group"], info["kc_shared_all"]) == ("", "", True)
    async with deps.sessions() as s:
        row = (await s.execute(select(AuditEvent).where(AuditEvent.action == "account.connect"))).scalar_one()
    assert (row.actor, row.source) == ("root", "LiteLLM plugin")
    assert row.after["shared_all"] and row.after["terms_confirmed"] and "token" not in str(row.after)


async def test_default_name_and_even_split(deps, fake_oauth):
    a = await _connect(deps, fake_oauth)
    assert a.label == "Claude (shared)" and a.shared_caps == {}
    assert await deps.redis.hget(keys.shared_caps(account_id=str(a.id)), "g-data") == "50"


async def test_terms_not_confirmed(deps):
    assert "terms" in await _refused(400, _start(deps, terms=False))


async def test_only_realm_admins(deps, fake_oauth):
    await _refused(403, _start(deps, who=BEN_GA))
    a = await _connect(deps, fake_oauth)
    await _refused(403, shared.relogin(deps, BEN_GA, a.id))
    await _refused(403, groupaccounts.relogin(deps, BEN_GA, a.id))


async def test_another_admin_cannot_finish_my_sign_in(deps, fake_oauth):
    """Login CSRF: the sign-in is bound to who started it; a group login is no way around it either."""
    st = await _start(deps)
    await _refused(404, _finish(deps, fake_oauth, st, who=SUE))
    await _refused(404, shared.login_status(deps, SUE, st.login_id))
    await _refused(404, groupaccounts.login_status(deps, ROOT, st.login_id))
    mine = await logins.start(deps, "root", "g-data", "claude")
    await _refused(404, shared.login_status(deps, ROOT, mine.login_id))  # a personal sign-in is not a shared one


async def test_admin_role_lost_before_the_sign_in_ends(deps, fake_oauth):
    st = await _start(deps)
    async with deps.sessions() as s, s.begin():
        await s.execute(delete(Role).where(Role.user_id == "root", Role.role == "keyconnect-admin"))
    out = await logins.finish_redirect(deps, "root", st.login_id, fake_oauth.approve(st.authorize_url, "x"))
    assert out.status == "failed" and out.account_id is None
    async with deps.sessions() as s:
        assert (await s.execute(select(Account).where(Account.shared_all))).first() is None


async def test_provider_ends_it_another_admin_signs_in_again(deps, fake_oauth):
    a = await _connect(deps, fake_oauth, label="Company Claude", cap=30)
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, a.id)).status = "needs_login"
    st = await shared.relogin(deps, SUE, a.id)
    out = await _finish(deps, fake_oauth, st, who=SUE)
    assert out.status == "done" and out.account_id == a.id
    async with deps.sessions() as s:
        b = await s.get(Account, a.id)
        row = (await s.execute(select(AuditEvent).where(AuditEvent.action == "account.relogin"))).scalar_one()
    assert (b.status, b.shared_caps, b.label, b.owner_id) == ("active", {"*": 30}, "Company Claude", None)
    assert row.actor == "sue" and row.object_id == str(a.id)


async def test_the_admin_who_connected_it_leaves(deps, fake_oauth):
    a = await _connect(deps, fake_oauth)
    async with deps.sessions() as s, s.begin():
        (await s.get(User, "root")).status = "suspended"
    async with deps.sessions() as s, s.begin():
        await shared.mirror_caps(s, deps.redis)
        assert (await s.get(Account, a.id)).status == "active"
    assert str(a.id) in await deps.redis.smembers(keys.group_accounts(group_id="g-data"))


async def test_cancel_frees_the_place(deps):
    """At most 3 open sign-ins: closing the window cancels, so trying again works."""
    for _ in range(4):
        st = await _start(deps)
        await shared.login_cancel(deps, ROOT, st.login_id)
    assert (await shared.login_status(deps, ROOT, st.login_id)).status == "cancelled"


async def test_relogin_needs_a_shared_sign_in(deps):
    await _refused(404, shared.relogin(deps, ROOT, uuid.uuid4()))
    a = await shared.connect(deps, ROOT, "deepseek", {"api_key": "sk-company-1"}, 200)
    await _refused(400, shared.relogin(deps, ROOT, a.id))


async def test_catalogue_lists_every_provider_that_can_be_capped(deps):
    async with deps.sessions() as s:
        rows = await shared.catalogue(s)
    by = {r["id"]: r for r in rows}
    assert by["claude"]["sign_in"] == "paste" and by["claude"]["terms"]
    assert by["copilot"]["sign_in"] == "device"
    assert by["deepseek"]["sign_in"] == "api_key" and by["deepseek"]["popular"] and not by["deepseek"]["terms"]
    assert by["deepseek"]["needs_weekly_budget"] and by["deepseek"]["fields"][0]["name"] == "api_key"
    assert "secret" not in str({k: v for k, v in by["gemini"].items() if k != "fields"}).lower()  # no OAuth client data


async def test_admin_role_lost_during_sign_in_again_from_the_app(deps, fake_oauth):
    """The app's own sign-in route reaches a shared account for a realm admin: the role is checked at the end too."""
    a = await _connect(deps, fake_oauth)
    st = await logins.start(deps, Actor("sue", is_admin=True), "g-platform", "claude", a.id)
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, a.id)).status = "needs_login"
        await s.execute(delete(Role).where(Role.user_id == "sue", Role.role == "keyconnect-admin"))
    out = await logins.finish_redirect(deps, "sue", st.login_id, fake_oauth.approve(st.authorize_url, "acct-co"))
    assert out.status == "failed"
    async with deps.sessions() as s:
        assert (await s.get(Account, a.id)).status == "needs_login"
