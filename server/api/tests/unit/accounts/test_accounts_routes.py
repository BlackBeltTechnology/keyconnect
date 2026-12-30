"""L1: `/api/app/providers|accounts|logins` and `/api/web/accounts` on the wired accounts `Deps`; the
principal is overridden (sessions and bearer checks are WP-websec's)."""

from datetime import datetime, timedelta

import httpx
import pytest
from keyconnect_api.accounts import service
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, app_principal, web_csrf, web_principal
from keyconnect_api.db.models import Gift, QuotaSnapshot


@pytest.fixture
async def api(deps):
    service.set_deps(deps)
    app = create_app()
    who = {"p": Principal("ben", "g-platform", "one", False, "app")}
    app.dependency_overrides[app_principal] = lambda: who["p"]
    app.dependency_overrides[web_principal] = lambda: who["p"]
    app.dependency_overrides[web_csrf] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
        c.who = who  # type: ignore[attr-defined]
        yield c
    service.set_deps(None)


def _no_secret(r: httpx.Response, *secrets: str) -> None:
    for s in (*secrets, "sk-ant-oat"):
        assert s not in r.text


async def test_providers_closed_list(api):
    r = await api.get("/api/app/providers")
    assert r.status_code == 200
    by_id = {p["id"]: p for p in r.json()}
    assert by_id["claude"]["login"] == "browser" and by_id["claude"]["plan"] == "subscription_window"
    assert by_id["deepseek"]["needs_weekly_budget"] is True and by_id["claude"]["needs_weekly_budget"] is False
    assert "qwen" not in by_id


async def test_browser_login_round_trip_and_account_list(api, fake_oauth, deps):
    r = await api.post("/api/app/logins", json={"provider_id": "claude"})
    assert r.status_code == 201
    st = r.json()
    assert st["kind"] == "browser" and st["authorize_url"].startswith("https://") and st["device"] is None
    s = await api.get(f"/api/app/logins/{st['login_id']}")
    assert s.json()["status"] == "pending" and s.json()["authorize_url"] == st["authorize_url"]  # Reopen browser
    url = fake_oauth.approve(st["authorize_url"], "acct-1")
    r = await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    assert r.status_code == 200 and r.json()["status"] == "done"
    aid = r.json()["account_id"]
    tokens = [*fake_oauth.access_tokens, *fake_oauth.refresh_tokens]
    assert tokens
    for path in ("/api/app/accounts", "/api/web/accounts", f"/api/web/accounts/{aid}"):
        got = await api.get(path)
        assert got.status_code == 200
        _no_secret(got, *tokens)
    own = (await api.get("/api/app/accounts")).json()
    assert [a["id"] for a in own] == [aid]
    a = own[0]
    assert a["status"] == "active" and a["provider"] == "claude" and a["windows"] == [] and a["left_pct"] is None
    assert a["limit_pct"] == 50 and a["limit_min_pct"] == 10 and a["limit_max_pct"] == 80


async def test_cancel_and_foreign_login(api):
    st = (await api.post("/api/app/logins", json={"provider_id": "claude"})).json()
    api.who["p"] = Principal("priya", "g-platform", "one", False, "app")
    assert (await api.get(f"/api/app/logins/{st['login_id']}")).status_code == 404
    assert (await api.delete(f"/api/app/logins/{st['login_id']}")).status_code == 404
    api.who["p"] = Principal("ben", "g-platform", "one", False, "app")
    assert (await api.delete(f"/api/app/logins/{st['login_id']}")).status_code == 204
    assert (await api.get(f"/api/app/logins/{st['login_id']}")).json()["status"] == "cancelled"


async def test_device_login_start(api):
    r = await api.post("/api/app/logins", json={"provider_id": "copilot"})
    assert r.status_code == 201
    st = r.json()
    assert st["kind"] == "device" and st["authorize_url"] is None
    assert st["device"]["user_code"] and st["device"]["verification_uri"].startswith("https://")
    await api.delete(f"/api/app/logins/{st['login_id']}")


async def test_device_code_fallback_for_a_busy_loopback_port(api):
    """6.11 server half: a browser-login provider with a device flow offers it; the app asks for it at start."""
    by_id = {p["id"]: p for p in (await api.get("/api/app/providers")).json()}
    assert by_id["chatgpt"]["login"] == "browser" and by_id["chatgpt"]["device_code_fallback"] is True
    assert by_id["claude"]["device_code_fallback"] is False and by_id["copilot"]["device_code_fallback"] is False
    browser = await api.post("/api/app/logins", json={"provider_id": "chatgpt"})
    assert browser.status_code == 201 and browser.json()["kind"] == "browser"
    r = await api.post("/api/app/logins", json={"provider_id": "chatgpt", "use_device_code": True})
    assert r.status_code == 201, r.text
    st = r.json()
    assert st["kind"] == "device" and st["authorize_url"] is None and st["device"]["user_code"]
    no = await api.post("/api/app/logins", json={"provider_id": "claude", "use_device_code": True})
    assert no.status_code == 400
    for login in (browser.json(), st):
        await api.delete(f"/api/app/logins/{login['login_id']}")


async def test_snapshot_older_than_2_h_reads_unknown(api, deps, clock):
    """12.16 server half: "Usage unknown, shared use paused" once a window snapshot is older than 2 h."""
    zid = (await api.post("/api/app/accounts", json={"provider_id": "zai_glm", "api_key": "zai-2"})).json()["id"]
    async with deps.sessions() as s, s.begin():
        for window, age_s in (("5h", 2 * 3600 + 60), ("7d", 3600)):
            s.add(
                QuotaSnapshot(
                    account_id=zid,
                    window=window,
                    used_pct=20.0,
                    reset_at=None,
                    source="header",
                    observed_at=deps.now_dt() - timedelta(seconds=age_s),
                )
            )
    for path in ("/api/app/accounts", f"/api/web/accounts/{zid}"):
        body = (await api.get(path)).json()
        acct = next(x for x in body if x["id"] == zid) if isinstance(body, list) else body
        assert {w["window"]: w["known"] for w in acct["windows"]} == {"5h": False, "7d": True}, path
        # usage-kpis "instead of a percentage": an unknown window has no used_pct, and "left" counts known ones
        assert {w["window"]: w["used_pct"] for w in acct["windows"]} == {"5h": None, "7d": 20.0}, path
    assert next(x for x in (await api.get("/api/app/accounts")).json() if x["id"] == zid)["left_pct"] == 80.0
    # 9.11: the last known value and its time stay, so a signed-out row keeps its usage (dimmed, "Last known 2 h ago")
    for path in ("/api/app/accounts", f"/api/web/accounts/{zid}"):
        body = (await api.get(path)).json()
        acct = next(x for x in body if x["id"] == zid) if isinstance(body, list) else body
        ws = {w["window"]: w for w in acct["windows"]}
        assert ws["5h"]["last_used_pct"] == 20.0 and ws["7d"]["last_used_pct"] == 20.0, path
        seen = datetime.fromisoformat(ws["5h"]["observed_at"])
        assert abs((deps.now_dt() - seen).total_seconds() - (2 * 3600 + 60)) < 1, path


async def test_api_key_account_windows_gifts_and_disconnect(api, deps):
    r = await api.post(
        "/api/app/accounts", json={"provider_id": "deepseek", "api_key": "sk-secret-1", "weekly_budget_usd": 40}
    )
    assert r.status_code == 201
    _no_secret(r, "sk-secret-1")
    a = r.json()
    assert a["plan"] == "metered" and a["weekly_budget_usd"] == 40
    zr = await api.post("/api/app/accounts", json={"provider_id": "zai_glm", "api_key": "zai-1"})
    zid = zr.json()["id"]
    async with deps.sessions() as s, s.begin():
        s.add(
            QuotaSnapshot(
                account_id=zid,
                window="5h",
                used_pct=30.0,
                reset_at=deps.now_dt() + timedelta(hours=2),
                source="header",
                observed_at=deps.now_dt(),
            )
        )
        s.add(
            QuotaSnapshot(
                account_id=zid, window="7d", used_pct=60.0, reset_at=None, source="header", observed_at=deps.now_dt()
            )
        )
        s.add(Gift(group_id="g-platform", account_id=zid, giver_id="ben", receiver_id="priya", amount=12, unit="pct"))
    own = {x["id"]: x for x in (await api.get("/api/app/accounts")).json()}
    z = own[zid]
    assert {w["window"]: w["used_pct"] for w in z["windows"]} == {"5h": 30.0, "7d": 60.0}
    assert z["left_pct"] == 40.0 and z["limit_min_pct"] == 15
    assert z["gifts_given"][0]["receiver"] == {"user_id": "priya", "name": "Priya"}
    assert z["gifts_given"][0]["window_label"] == "every week"  # gifts follow the longest window (5h, 7d)
    web = (await api.get("/api/web/accounts")).json()
    assert {x["id"] for x in web} == {a["id"], zid} and web[0]["owner"]["user_id"] == "ben"

    assert (await api.delete(f"/api/app/accounts/{zid}")).status_code == 204
    assert {x["id"] for x in (await api.get("/api/app/accounts")).json()} == {a["id"]}
    assert (await api.get(f"/api/web/accounts/{zid}")).status_code == 404


async def test_web_group_scope(api, deps):
    r = await api.post("/api/app/accounts", json={"provider_id": "zai_glm", "api_key": "zai-1"})
    aid = r.json()["id"]
    api.who["p"] = Principal("ana", "g-data", "one", False, "web")
    assert (await api.get("/api/web/accounts")).json() == []
    g = await api.get(f"/api/web/accounts/{aid}")
    assert g.status_code == 404 and "zai" not in g.text
    api.who["p"] = Principal("nobody", None, "none", False, "web")
    assert (await api.get("/api/web/accounts")).status_code == 403
    assert (await api.get("/api/app/accounts")).status_code == 403  # identity spec: no group gets no accounts
    assert (await api.post("/api/app/logins", json={"provider_id": "claude"})).status_code == 403


async def test_5_21_app_accounts_needs_exactly_one_group(api):
    """E306 / identity "Member signed in without a group": 403 "You need an invite..." and no `accounts` field."""
    api.who["p"] = Principal("ben", None, "none", False, "app")
    r = await api.get("/api/app/accounts")
    assert r.status_code == 403
    assert (
        r.json()["error"]["message"] == "You need an invite to join KeyConnect. Ask a group admin for an invite link."
    )
    assert "accounts" not in r.json()


async def test_rename_route_and_names_in_lists(api, fake_oauth):
    """subscription-accounts "Account names": PATCH checks the name, lists carry it with the provider name."""
    ids = []
    for acct, label in (("acct-1", None), ("acct-2", "Work")):
        body = {"provider_id": "claude", **({"label": label} if label else {})}
        st = (await api.post("/api/app/logins", json=body)).json()
        url = fake_oauth.approve(st["authorize_url"], acct)
        ids.append((await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})).json())
    own = (await api.get("/api/app/accounts")).json()
    assert [(a["label"], a["provider_name"]) for a in own] == [("Claude", "Claude"), ("Work", "Claude")]
    aid = own[0]["id"]
    r = await api.patch(f"/api/app/accounts/{aid}", json={"label": " Home "})
    assert r.status_code == 200 and r.json()["label"] == "Home" and r.json()["provider_name"] == "Claude"
    assert (await api.patch(f"/api/app/accounts/{aid}", json={"label": "work"})).status_code == 409
    bad = await api.patch(f"/api/app/accounts/{aid}", json={"label": "a\x07b"})
    assert bad.status_code == 400 and bad.json()["error"]["message"] == "Names can't contain control characters."
    assert (await api.patch(f"/api/app/accounts/{aid}", json={"label": "x" * 41})).status_code == 400
    assert (await api.patch(f"/api/app/accounts/{aid}", json={"label": "x", "plan": "free"})).status_code == 422
    web = (await api.get("/api/web/accounts")).json()
    assert sorted((a["label"], a["provider_name"]) for a in web) == [("Home", "Claude"), ("Work", "Claude")]
    api.who["p"] = Principal("priya", "g-platform", "one", False, "app")
    assert (await api.patch(f"/api/app/accounts/{aid}", json={"label": "Mine"})).status_code == 404


async def test_same_identity_status_message(api, fake_oauth):
    results = []
    for body in ({"provider_id": "claude", "label": "Work"}, {"provider_id": "claude"}):
        st = (await api.post("/api/app/logins", json=body)).json()
        url = fake_oauth.approve(st["authorize_url"], "acct-1")  # the browser kept the same Claude session
        r = await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
        results.append(r.json())
    assert [r["status"] for r in results] == ["done", "failed"]
    assert results[1]["message"].startswith("This Claude account (acct-1@example.com) is already connected as 'Work'.")


async def test_providers_name_the_sign_in_site(api):
    by_id = {p["id"]: p for p in (await api.get("/api/app/providers")).json()}
    assert by_id["claude"]["sign_in_site"] == "claude.ai"
    assert by_id["chatgpt"]["sign_in_site"] == "chatgpt.com"
    assert by_id["gemini"]["sign_in_site"] is None  # Google shows its account chooser: no sign-out needed
    assert by_id["deepseek"]["sign_in_site"] is None


async def test_plan_fee_and_email_in_own_accounts_and_patch_fee(api, fake_oauth):
    """subscription-accounts "Plan fee from the detected plan": no fee at connect, the plan names the price, the
    owner may correct it ("Plan fee") and clear it back; the provider email is the owner's only."""
    fake_oauth.plans["acct-1"] = {"organization": {"rate_limit_tier": "default_claude_max_5x"}}
    st = (await api.post("/api/app/logins", json={"provider_id": "claude"})).json()
    url = fake_oauth.approve(st["authorize_url"], "acct-1")
    await api.post(f"/api/app/logins/{st['login_id']}/redirect", json={"redirect_url": url})
    (a,) = (await api.get("/api/app/accounts")).json()
    assert (a["plan_name"], float(a["fee_usd"]), a["fee_by_owner"]) == ("Max", 100, False)
    assert a["provider_email"] == "acct-1@example.com"
    r = await api.patch(f"/api/app/accounts/{a['id']}", json={"fee_usd": "90.50"})
    assert r.status_code == 200 and (float(r.json()["fee_usd"]), r.json()["fee_by_owner"]) == (90.5, True)
    assert r.json()["label"] == "Claude"
    r = await api.patch(f"/api/app/accounts/{a['id']}", json={"fee_usd": None})
    assert (float(r.json()["fee_usd"]), r.json()["fee_by_owner"]) == (100, False)
    assert (await api.patch(f"/api/app/accounts/{a['id']}", json={"fee_usd": "-1"})).status_code in (400, 422)
    assert (await api.patch(f"/api/app/accounts/{a['id']}", json={})).status_code == 400
    web = (await api.get("/api/web/accounts")).json()
    assert "provider_email" not in web[0]  # group members never see the provider email


async def test_providers_carry_no_default_fee(api):
    assert all("default_fee_usd" not in p for p in (await api.get("/api/app/providers")).json())
