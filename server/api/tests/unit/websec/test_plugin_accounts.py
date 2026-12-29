"""Plugin Accounts and providers page APIs (admin-plugin "Accounts and providers page", "Pausing accounts and
providers"; tasks 6.2, 6.9, 6.15): account list without secrets, admin pause/resume (= litellm-admin admin disable),
provider pause, gifts with "End gift"."""

import datetime as dt
import types
import uuid
from decimal import Decimal

import pytest
from keyconnect_api.db import models
from sqlalchemy import select


@pytest.fixture
async def boss(ws, db, client, keycloak, msvc, pl):
    await pl.person(db, "u-boss", "g-platform", "Ben Okafor", admin=True)
    await pl.person(db, "u-derek", "g-platform", "Derek Hale")
    await pl.person(db, "u-priya", "g-platform", "Priya Nair")
    return await pl.login(client, keycloak)


async def audit_rows(db, action):
    async with db() as s:
        q = select(models.AuditEvent).where(models.AuditEvent.action == action)
        return list((await s.execute(q)).scalars())


async def events_for(db, uid):
    async with db() as s:
        q = select(models.AppEventRow).where(models.AppEventRow.user_id == uid)
        return [e.type for e in (await s.execute(q)).scalars()]


async def test_accounts_listed_by_provider_without_secrets(db, boss, pl):
    """Scenario "Grouped by provider": owner, group, status, limit; no credential or provider email."""
    await pl.account(db, "u-derek", "g-platform", "<img src=x onerror=alert(1)>", provider_email="derek@example.com")
    r = await boss.get("/accounts")
    assert r.status_code == 200
    (a,) = r.json()["accounts"]
    assert a["label"] == "<img src=x onerror=alert(1)>" and a["provider"] == "anthropic"
    assert a["owner"] == {"user_id": "u-derek", "name": "Derek Hale"} and a["group"]["name"] == "platform"
    assert a["status"] == "active" and a["limit_pct"] == 70 and a["shared"] is False
    assert "derek@example.com" not in r.text and "provider_email" not in r.text
    (p,) = r.json()["providers"]
    assert p["id"] == "anthropic" and p["accounts"] == 1 and p["paused"] is False


async def test_pause_one_account_matches_admin_disable(db, boss, pl, msvc, redis):
    """Scenario "Pause one account": no request goes to it (redis-kc), Derek sees "Paused", audit row."""
    aid = await pl.account(db, "u-derek", "g-platform", "Claude Pro")
    r = await boss.send("POST", f"/accounts/{aid}/pause")
    assert r.status_code == 200, r.text
    async with db() as s:
        a = await s.get(models.Account, aid)
    assert (a.admin_disabled, a.status, a.paused_by) == (True, "paused", "admin")
    writes = [b for m, p, b in msvc.calls if p == "/model/update"]
    assert writes and writes[-1]["model_info"]["kc_status"] == "paused"
    assert await redis.hget(f"kc:acct:{aid}", "status") == "paused"
    (row,) = await audit_rows(db, "account.admin_disable")
    assert row.source == "LiteLLM plugin" and row.actor == "u-boss"
    assert "account.changed" in await events_for(db, "u-derek")
    r = await boss.send("POST", f"/accounts/{aid}/resume")
    assert r.status_code == 200
    async with db() as s:
        a = await s.get(models.Account, aid)
    assert (a.admin_disabled, a.status, a.paused_by) == (False, "active", None)
    assert await redis.hget(f"kc:acct:{aid}", "status") == "active"


async def test_pause_refused_while_litellm_is_down(db, boss, pl, msvc):
    """The deployment must say paused, or reconcile would read the row as an admin re-enable: nothing changes."""
    aid = await pl.account(db, "u-derek", "g-platform", "Claude Pro")
    msvc.fail["/model/update"] = 503
    assert (await boss.send("POST", f"/accounts/{aid}/pause")).status_code == 503
    async with db() as s:
        assert (await s.get(models.Account, aid)).status == "active"


async def test_provider_pause_pauses_every_account(db, boss, pl, redis):
    """Scenario "Provider outage": no request goes to any Claude account, owners see "Paused", audited."""
    a1 = await pl.account(db, "u-derek", "g-platform", "Claude Pro")
    a2 = await pl.account(db, "u-boss", "g-platform", "Claude Max")
    other = await pl.account(db, "u-boss", "g-platform", "GPT", provider="chatgpt", family="openai")
    r = await boss.send("POST", "/providers/anthropic/pause")
    assert r.status_code == 200 and r.json()["paused"] == 2
    for aid in (a1, a2):
        assert await redis.hget(f"kc:acct:{aid}", "status") == "paused"
    async with db() as s:
        assert (await s.get(models.Account, other)).status == "active"
    assert len(await audit_rows(db, "provider.pause")) == 1
    prov = {p["id"]: p for p in (await boss.get("/accounts")).json()["providers"]}
    assert prov["anthropic"]["paused"] is True and prov["chatgpt"]["paused"] is False
    assert (await boss.send("POST", "/providers/anthropic/resume")).json()["resumed"] == 2


async def test_end_gift_notifies_both(db, boss, pl):
    """Scenario "Gift given by mistake"."""
    aid = await pl.account(db, "u-boss", "g-platform", "Claude Max")
    async with db() as s:
        g = models.Gift(
            group_id="g-platform",
            account_id=aid,
            giver_id="u-boss",
            receiver_id="u-priya",
            amount=Decimal(20),
            unit="pct",
            status="active",
            approved_at=dt.datetime.now(dt.UTC),
        )
        s.add(g)
        await s.commit()
        gid = g.id
    listed = (await boss.get("/gifts")).json()
    assert [x["id"] for x in listed] == [str(gid)]
    assert listed[0]["giver"]["name"] == "Ben Okafor" and listed[0]["receiver"]["name"] == "Priya Nair"
    assert (await boss.send("POST", f"/gifts/{gid}/end")).status_code == 200
    async with db() as s:
        assert (await s.get(models.Gift, gid)).status == "ended"
    assert "gift.ended" in await events_for(db, "u-priya") and "gift.ended" in await events_for(db, "u-boss")
    (row,) = await audit_rows(db, "gift.end")
    assert row.source == "LiteLLM plugin"
    assert (await boss.get("/gifts")).json() == []


# ---------------------------------------------------------------- providers shared with all groups (D18, task 8.2)
async def _shared(db, pl, caps=None):
    return await pl.account(
        db,
        None,
        None,
        "Company DeepSeek key",
        plan="metered",
        provider="deepseek",
        family="deepseek",
        limit_pct=None,
        shared_all=True,
        shared_caps=caps or {},
        key_end="91ab",
        weekly_budget_usd=200,
    )


async def _spend(db, aid, group, usd, actual=None):
    import uuid

    async with db() as s:
        s.add(
            models.RequestEventRow(
                request_id=uuid.uuid4().hex,
                ts=dt.datetime.now(dt.UTC),
                user_id="u-derek",
                group_id=group,
                source="shared",
                model="deepseek/deepseek-chat",
                dialect="openai",
                status_class="success",
                origin="none",
                http_status=200,
                account_id=aid,
                cost_list_usd=usd,
                cost_actual_usd=actual,
            )
        )
        await s.commit()


async def test_shared_provider_listed_with_group_caps_and_spend(db, boss, pl):
    """Accounts and providers: "Shared with all groups", the key's last 4 only, each group's cap and spend."""
    await pl.group(db, "g-data")
    aid = await _shared(db, pl, caps={"g-data": 10})
    await _spend(db, aid, "g-platform", 4.0)
    await _spend(db, aid, "g-platform", 2.0, actual=1.5)
    r = await boss.get("/accounts")
    (a,) = [x for x in r.json()["accounts"] if x["shared"]]
    assert (a["owner"], a["group"], a["key_end"], a["weekly_budget_usd"]) == (None, None, "91ab", 200)
    assert a["group_caps"] == {"data": 10, "platform": 50}
    assert a["group_spent"] == {"platform": 5.5}
    assert "api_key" not in r.text


# ---------------------------------------------------------------- group accounts (D24, task 9.10 plugin part)
async def test_group_account_listed_with_its_group_and_manager(db, boss, pl):
    """A group account (no owner, a group, `managed_by`) is not "Shared with all groups": the row names its group
    and who manages it; a shared provider and a personal account carry no `managed_by`."""
    gid = await pl.account(db, None, "g-platform", "Team Claude", limit_pct=100, managed_by="u-priya")
    await pl.account(db, "u-derek", "g-platform", "Claude Pro")
    await _shared(db, pl)
    rows = {a["label"]: a for a in (await boss.get("/accounts")).json()["accounts"]}
    ga = rows["Team Claude"]
    assert ga["id"] == str(gid) and ga["owner"] is None and ga["shared"] is False
    assert ga["group"]["name"] == "platform" and ga["managed_by"] == {"user_id": "u-priya", "name": "Priya Nair"}
    assert rows["Claude Pro"]["managed_by"] is None and rows["Company DeepSeek key"]["managed_by"] is None


@pytest.mark.parametrize("shared", [False, True])
async def test_realm_admin_disconnects_a_group_account_or_shared_provider(db, boss, pl, monkeypatch, shared):
    """Disconnect on Accounts with the realm-admin actor, source "LiteLLM plugin"; CSRF required."""
    from keyconnect_api.accounts import disconnect

    calls = []

    async def fake(deps, actor, account_id):
        calls.append((actor, account_id))

    monkeypatch.setattr(disconnect, "disconnect", fake)
    monkeypatch.setattr("keyconnect_api.accounts.service.get", lambda: None)
    if shared:
        aid = await _shared(db, pl)
    else:
        aid = await pl.account(db, None, "g-platform", "Team Claude", limit_pct=100, managed_by="u-priya")
    assert (await boss.send("DELETE", f"/accounts/{aid}", csrf=False)).status_code == 403
    assert calls == []
    r = await boss.send("DELETE", f"/accounts/{aid}")
    assert r.status_code == 204, r.text
    ((actor, account_id),) = calls
    assert (actor.user_id, actor.is_admin, actor.source, account_id) == ("u-boss", True, "LiteLLM plugin", aid)


@pytest.mark.parametrize("owner", ["u-derek", "u-boss"])
async def test_a_persons_account_is_not_disconnected_here(db, boss, pl, monkeypatch, owner):
    """404 for every personal account, the admin's own too: its owner disconnects it in the desktop app."""
    from keyconnect_api.accounts import disconnect

    calls = []

    async def fake(*a):
        calls.append(a)

    monkeypatch.setattr(disconnect, "disconnect", fake)
    aid = await pl.account(db, owner, "g-platform", "Claude Pro")
    assert (await boss.send("DELETE", f"/accounts/{aid}")).status_code == 404
    assert (await boss.send("DELETE", f"/accounts/{uuid.uuid4()}")).status_code == 404
    assert calls == []


async def test_add_shared_provider(db, boss, pl, monkeypatch):
    """The dialog's "Check and add": realm admin actor, source "LiteLLM plugin", CSRF required."""
    from keyconnect_api.accounts import shared

    calls = []

    async def connect(deps, actor, provider, values, budget, cap=None, label=None, terms=False):
        calls.append((actor, provider, values, budget, cap, label))
        return types.SimpleNamespace(id="00000000-0000-0000-0000-000000000001")

    monkeypatch.setattr(shared, "connect", connect)
    monkeypatch.setattr("keyconnect_api.accounts.service.get", lambda: None)
    body = {"provider": "deepseek", "api_key": "sk-company-0091ab", "weekly_budget_usd": 200, "group_cap_pct": None}
    assert (await boss.send("POST", "/accounts/shared", body, csrf=False)).status_code == 403
    r = await boss.send("POST", "/accounts/shared", body)
    assert r.status_code == 201, r.text
    assert r.json() == {"id": "00000000-0000-0000-0000-000000000001"} and "sk-company" not in r.text
    r = await boss.send("POST", "/accounts/shared", {**body, "label": "Company DeepSeek key"})
    assert r.status_code == 201, r.text
    (actor, provider, values, budget, cap, label), named = calls
    assert (actor.user_id, actor.is_admin, actor.source) == ("u-boss", True, "LiteLLM plugin")
    assert (provider, values, budget, cap, label) == ("deepseek", {"api_key": "sk-company-0091ab"}, 200, None, None)
    assert named[5] == "Company DeepSeek key"


async def test_add_shared_provider_name_errors_pass_through(db, boss, monkeypatch):
    """The Name has the rules of other account names: a duplicate 409 and a bad length 400, with their messages."""
    from keyconnect_api.accounts import naming, shared

    async def connect(deps, actor, provider, values, budget, cap=None, label=None, terms=False):
        name = naming.clean(label)
        raise naming._bad(f"You already have an account named '{name}'.", 409, naming.Code.CONFLICT)

    monkeypatch.setattr(shared, "connect", connect)
    monkeypatch.setattr("keyconnect_api.accounts.service.get", lambda: None)
    body = {"provider": "deepseek", "api_key": "sk-company-0091ab", "weekly_budget_usd": 200}
    r = await boss.send("POST", "/accounts/shared", {**body, "label": "Company DeepSeek key"})
    assert r.status_code == 409 and "already have an account named 'Company DeepSeek key'" in r.text
    r = await boss.send("POST", "/accounts/shared", {**body, "label": "x" * 41})
    assert r.status_code == 400 and "Enter a name of 1 to 40 characters." in r.text


async def test_shared_sign_in_routes(db, boss, monkeypatch):
    """D30: every write needs the CSRF header; the actor is always the signed-in realm admin; the answers carry no
    token, verifier or state beyond the provider's own authorize URL."""
    import uuid

    from keyconnect_api.accounts import logins, shared

    lid, aid, calls = uuid.uuid4(), uuid.uuid4(), []

    async def start(deps, actor, provider, **kw):
        calls.append(("start", actor.user_id, provider, kw))
        return logins.Started(lid, "browser", "https://claude.ai/oauth/authorize?x=1", 53692, "/callback")

    async def again(deps, actor, account_id):
        calls.append(("again", actor.user_id, account_id))
        return logins.Started(lid, "device", verification_uri="https://x.test/device", user_code="AB-12", interval_s=5)

    async def redirect(deps, actor, login_id, url):
        calls.append(("redirect", actor.user_id, login_id, url))
        return logins.Status(login_id, "done", aid, None, None, "Company Claude", "boss@example.com")

    async def cancel(deps, actor, login_id):
        calls.append(("cancel", actor.user_id, login_id))

    for name, fn in (
        ("start_login", start),
        ("relogin", again),
        ("login_redirect", redirect),
        ("login_cancel", cancel),
    ):
        monkeypatch.setattr(shared, name, fn)
    monkeypatch.setattr("keyconnect_api.accounts.service.get", lambda: None)
    body = {"provider": "claude", "terms_confirmed": True, "group_cap_pct": 30, "label": "Company Claude"}
    assert (await boss.send("POST", "/accounts/shared/logins", body, csrf=False)).status_code == 403
    r = await boss.send("POST", "/accounts/shared/logins", body)
    assert r.status_code == 201 and (r.json()["kind"], r.json()["login_id"]) == ("paste", str(lid))
    r = await boss.send("POST", f"/accounts/{aid}/relogin", {})
    assert r.status_code == 201 and r.json()["user_code"] == "AB-12"
    url = "http://localhost:53692/callback?code=c&state=s"
    r = await boss.send("POST", f"/accounts/shared/logins/{lid}/redirect", {"redirect_url": url})
    assert r.json() == {"status": "done", "account_id": str(aid), "message": None}  # no provider email
    assert (await boss.send("DELETE", f"/accounts/shared/logins/{lid}")).status_code == 204
    assert [c[:2] for c in calls] == [(n, "u-boss") for n in ("start", "again", "redirect", "cancel")]
    assert calls[0][3] == {"terms_confirmed": True, "group_cap_pct": 30, "label": "Company Claude"}


async def test_shared_sign_in_listed_with_manager_and_group_use(db, boss, pl, redis):
    aid = await pl.account(
        db, None, None, "Company Claude", limit_pct=None, shared_all=True, managed_by="u-boss", status="needs_login"
    )
    await redis.sadd(f"kc:acct:{aid}:windows", "5h", "7d")
    await redis.hset(f"kc:win:{aid}:5h", mapping={"reset_ms": "10"})
    await redis.hset(f"kc:win:{aid}:7d", mapping={"reset_ms": "20"})
    await redis.hset(f"kc:attr:{aid}:5h:10", mapping={"shared:g-platform": "3"})
    await redis.hset(f"kc:attr:{aid}:7d:20", mapping={"shared:g-platform": "12.34"})
    (a,) = [x for x in (await boss.get("/accounts")).json()["accounts"] if x["shared"]]
    assert a["managed_by"]["user_id"] == "u-boss" and a["signed_out"] and a["needs_attention"]
    assert a["group_used_pct"] == {"platform": 12.3} and a["group_caps"] == {"platform": 100}


async def test_set_group_caps(db, boss, pl, msvc, redis):
    """Per-group cap set by the realm admin: stored, audited, mirrored to redis-kc."""
    await pl.group(db, "g-data")
    aid = await _shared(db, pl)
    r = await boss.send("PUT", f"/accounts/{aid}/caps", {"caps": {"g-data": 20}})
    assert r.status_code == 200, r.text
    assert await redis.hgetall(f"kc:acct:{aid}:caps") == {"g-data": "20", "g-platform": "50"}
    (row,) = await audit_rows(db, "account.shared_caps")
    assert row.source == "LiteLLM plugin" and row.after == {"caps": {"g-data": 20}}
    assert (await boss.send("PUT", f"/accounts/{aid}/caps", {"caps": {"g-data": 120}})).status_code == 400
