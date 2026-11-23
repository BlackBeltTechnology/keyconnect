"""WP-desktop L2: the signed-in app (`l2_driver`) against WP-accounts' and WP-websec's routes: who may call
`/api/app/*`, the device label in the web devices list, provider connect through the app (fake OAuth overlay,
skipped without it), API-key budget and fee values, device code states, busy loopback port, stale usage (tasks
12.10, 12.11, 12.16, 12.28, 12.31, 12.32, 12.42, 12.48, 12.50).

People are Keycloak users in a fresh group (WP-sharing's `people`); the app signs in through the browser.
"""

import base64
import hashlib
import json
import secrets
import socket
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from desktop_kit import CaptureProxy, Driver, build_driver, sign_in
from kcstack import PROXY, wait_until
from test_accounts_logins import (
    FAKE_OAUTH,
    POINT_AT_FAKE,
    fo,  # noqa: F401  (fixture)
)
from test_accounts_logins import _py as api_py
from test_accounts_reasoning import FAKE, POINT
from test_sharing_api import Person, account, people
from test_sync_events import admin_client, new_group
from test_websec_bff import ISSUER, Browser

APP = {"X-KeyConnect-App": "1.0.0"}

ACCOUNTS = """
import asyncio, json, sys
from sqlalchemy import select
from keyconnect_api.db.models import Account
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s:
        rows = (await s.execute(select(Account).where(Account.owner_id == sys.argv[1]))).scalars()
        print(json.dumps([{"id": str(a.id), "provider": a.provider_id, "status": a.status,
            "budget": a.weekly_budget_usd,
            "fee": None if a.subscription_fee_usd is None else str(a.subscription_fee_usd)} for a in rows]))
asyncio.run(main())
"""


def stored_accounts(uid: str) -> list[dict]:
    return json.loads(api_py(ACCOUNTS, uid))


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    build_driver()
    return admin_client(stack)


@pytest.fixture(scope="module")
def gid(kc) -> str:
    return new_group(kc, "desk")


@pytest.fixture(scope="module")
def deepseek_at_fake(fo) -> None:  # noqa: F811
    """DeepSeek's models list at the fake OAuth server (definitions take https URLs only) and its deployment at the
    fake provider: the connect check (`/models` + one cheap call through LiteLLM) never reaches api.deepseek.com,
    which refuses a made-up key on a runner with internet."""
    assert api_py(POINT, FAKE_OAUTH, f"deepseek={FAKE}/v1").strip() == "ok"


@pytest.fixture
def person(kc, gid) -> Person:
    return people(kc, gid, "Ana")[0]


@pytest.fixture
def server():
    s = CaptureProxy()
    yield s
    s.down()


@pytest.fixture
def app(person, server):
    d = Driver()
    assert sign_in(d, server, (person.id, person.username, person.password))["answer"] == {"ok": True}
    yield d
    d.close()


def web_token(p: Person, secret: str) -> str:
    """A kc-web access token (Authorization Code with the BFF's client secret)."""
    b = Browser()
    redirect = f"{PROXY}/api/web/auth/callback"
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = {
        "response_type": "code",
        "client_id": "kc-web",
        "redirect_uri": redirect,
        "scope": "openid",
        "state": "s1",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    done = b.keycloak_login(b.get(f"{ISSUER}/protocol/openid-connect/auth?{urlencode(q)}"), p.username, p.password)
    code = parse_qs(urlsplit(done.headers["location"]).query)["code"][0]
    tok = httpx.post(
        f"{ISSUER}/protocol/openid-connect/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "kc-web",
            "client_secret": secret,
            "code": code,
            "redirect_uri": redirect,
            "code_verifier": verifier,
        },
    )
    tok.raise_for_status()
    return tok.json()["access_token"]


def device_labels(p: Person) -> list[str]:
    b = Browser()
    b.sign_in(p.username, p.password)
    r = b.get("/api/web/devices")
    assert r.status_code == 200, r.text
    return [d["label"] for d in r.json()]


def test_only_the_desktop_bearer_reaches_app_routes(stack, person, app):
    """12.10 (E445): web session cookie -> 401; kc-web token (wrong azp) refused; the app's bearer -> 200."""
    b = Browser()
    b.sign_in(person.username, person.password)
    assert b.get("/api/app/accounts", headers=APP).status_code == 401
    web = web_token(person, stack["KEYCLOAK_WEB_CLIENT_SECRET"])
    r = httpx.get(f"{PROXY}/api/app/accounts", headers={**APP, "Authorization": f"Bearer {web}"})
    assert r.status_code == 401, r.text
    assert app.send("call", method="GET", path="/api/app/accounts") == {"ok": True, "body": []}


def test_device_label_from_the_os_name(person, server):
    """12.11 (E446): OS name `Ana's MacBook Pro ☕` -> the web devices list shows exactly that."""
    d = Driver()
    try:
        assert sign_in_as(d, server, person, os_name="Ana's MacBook Pro ☕") == {"ok": True}
        assert device_labels(person) == ["Ana's MacBook Pro ☕"]
    finally:
        d.close()


def sign_in_as(d: Driver, server: CaptureProxy, p: Person, **label) -> dict:
    from desktop_kit import DESKTOP_CLIENT, browser_login

    d.start("sign_in", server=server.origin, issuer=server.issuer, client_id=DESKTOP_CLIENT, **label)
    browser_login(d.event()["url"], p.username, p.password)
    return d.answer()


def test_device_label_setting_lengths(person, server):
    """12.42 (E4003): OS name "work-laptop"; Settings label of 0, 1, 64 chars shown after the next sign-in (0 ->
    the OS name); 65 chars not accepted (app check and server); the list keeps the old label until sign-in."""
    d = Driver()
    try:
        old = None
        for setting in ("", "x", "L" * 64):
            assert d.send("label_ok", label=setting) == {"ok": True}
            if old is not None:  # saved, not signed in again yet
                assert device_labels(person) == [old]
                assert d.send("sign_out", retry_ms=200)["ok"] is True
            assert sign_in_as(d, server, person, os_name="work-laptop", setting=setting) == {"ok": True}
            old = setting or "work-laptop"
            assert wait_until(lambda want=old: device_labels(person) == [want], timeout=15), device_labels(person)
        assert d.send("label_ok", label="L" * 65) == {"ok": False}
        r = d.send("call", method="PUT", path="/api/app/device", body={"label": "L" * 65, "app_version": "0.0.0"})
        assert r["error"] == "http" and r["status"] in (400, 422), r
        assert device_labels(person) == ["L" * 64]
    finally:
        d.close()


@pytest.mark.parametrize(
    "budget,saved",
    [(None, False), (0, False), (-5, False), (1, True), (12.5, False), (100_000, True), (100_001, False)],
)
def test_api_key_weekly_budget_values(deepseek_at_fake, app, person, budget, saved):
    """12.48 (E4009) budgets: only $1 and $100,000 are saved."""
    body = {"provider_id": "deepseek", "api_key": f"sk-{uuid.uuid4().hex}", "weekly_budget_usd": budget}
    r = app.send("call", method="POST", path="/api/app/accounts", body=body)
    assert ("ok" in r) is saved, r
    rows = stored_accounts(person.id)
    assert [a["budget"] for a in rows] == ([budget] if saved else [])
    if not saved:
        assert r["error"] == "http" and r["status"] in (400, 422), r


@pytest.mark.parametrize("fee", [None, 0, 19.99, -1])
def test_api_key_fee_sent_by_an_older_app_is_ignored(deepseek_at_fake, app, person, fee):
    """12.48 (E4009) as amended (plan fee from the detected plan): no fee at connect; a fee an older app still
    sends is ignored, never stored and never refused."""
    body = {"provider_id": "deepseek", "api_key": f"sk-{uuid.uuid4().hex}", "weekly_budget_usd": 1, "fee_usd": fee}
    r = app.send("call", method="POST", path="/api/app/accounts", body=body)
    assert r["ok"] is True, r
    assert [a["fee"] for a in stored_accounts(person.id)] == [None]


def connect(app: Driver, fo, body: dict) -> dict:  # noqa: F811
    """The app's Connect: start, the browser approves at the fake provider, its redirect hits the app's
    loopback listener; returns the app's answer."""
    app.start("provider_login", body=body)
    url = app.event()["url"]
    approved = fo.post("/_control/approve", json={"authorize_url": url, "account": f"acct-{uuid.uuid4().hex[:6]}"})
    assert httpx.get(approved.json()["redirect_url"], timeout=30).status_code == 200
    return app.answer(timeout=60)


def test_connect_sends_only_the_redirect_and_keeps_no_tokens(app, server, person, fo):  # noqa: F811
    """12.28 (E468): the app posts the redirect URL only to keyconnect-api, makes 0 provider token calls, and its
    files and keychain hold no `sk-ant-oat` or refresh token. 12.31 (E472, as amended): no fee at connect; the plan
    is unknown here, so the fee stays null."""
    fo.post("/_control/reset")
    done = connect(app, fo, {"provider_id": "claude"})
    assert done["ok"] is True and done["body"]["status"] == "done", done
    tokens = [*fo.get("/_control/tokens").json()["access"], *fo.get("/_control/tokens").json()["refresh"]]
    assert tokens
    posted = [r for r in server.requests if r["path"].endswith("/redirect")]
    assert len(posted) == 1 and posted[0]["path"].startswith("/api/app/logins/")
    assert "code=" in json.loads(posted[0]["body"])["redirect_url"]
    assert not [r for r in server.requests if "/oauth/token" in r["path"] or "fake-oauth" in r["path"]]
    assert len([c for c in fo.get("/_control/calls").json() if c["kind"] == "code"]) == 1  # the server's exchange
    # The app's whole observable output and outbound traffic: no provider token.
    seen = json.dumps(server.requests) + json.dumps(done)
    assert "sk-ant-oat" not in seen and not [t for t in tokens if t in seen]
    keychain = app.send("stored")
    assert keychain == {"refresh": True}  # only the KeyConnect refresh token, under the server's key
    (row,) = stored_accounts(person.id)
    assert row["fee"] is None and row["provider"] == "claude"
    (listed,) = app.send("call", method="GET", path="/api/app/accounts")["body"]
    assert (listed["fee_usd"], listed["plan_name"]) == (None, None)  # Metrics: "Value this month" without a fee


def test_device_code_states(app, fo, clock):  # noqa: F811
    """12.50 (E4011): expiry -> "The code expired, start again"; deny -> "Sign-in was denied"; with 2 pending logins
    the device code login is the 3rd and a 4th start is refused."""
    fo.post("/_control/reset")

    def start() -> dict:
        r = app.send("provider_login", body={"provider_id": "copilot"})
        assert r.get("ok") is True and r["body"]["kind"] == "device", r
        return r["body"]

    def status(st: dict) -> dict:
        return app.send("call", method="GET", path=f"/api/app/logins/{st['login_id']}")["body"]

    denied = start()
    fo.post("/_control/device", json={"user_code": denied["device"]["user_code"], "answers": ["access_denied"]})
    assert wait_until(lambda: status(denied)["status"] == "denied", timeout=40, interval=1)
    assert status(denied)["message"] == "Sign-in was denied"

    for _ in range(2):  # two browser logins left pending
        assert app.send("call", method="POST", path="/api/app/logins", body={"provider_id": "claude"})["ok"]
    third = start()
    fo.post(
        "/_control/device",
        json={"user_code": third["device"]["user_code"], "answers": ["authorization_pending"] * 1000},
    )
    fourth = app.send("call", method="POST", path="/api/app/logins", body={"provider_id": "copilot"})
    assert fourth["error"] == "http" and fourth["status"] in (409, 429), fourth
    clock.advance(901)
    assert wait_until(lambda: status(third)["status"] == "expired", timeout=40, interval=1)
    assert status(third)["message"] == "The code expired, start again"


def test_busy_port_offers_a_code_only_where_supported(app, fo):  # noqa: F811
    """12.32 (E473): each provider's loopback port is held by another process (ChatGPT 1455, Claude 53692). Both
    show "Port N is in use by another program"; only ChatGPT (`device_code_fallback`) offers "Use a code instead",
    which starts a device code login on the same definition. The view passes the provider's flag like this test."""
    fo.post("/_control/reset")
    api_py(POINT_AT_FAKE, FAKE_OAUTH, "chatgpt")
    listed = {p["id"]: p for p in app.send("call", method="GET", path="/api/app/providers")["body"]}
    held = [socket.create_server(("127.0.0.1", port)) for port in (1455, 53692)]
    try:
        for pid, port, offered in (("chatgpt", 1455, True), ("claude", 53692, False)):
            flag = listed[pid]["device_code_fallback"]
            r = app.send("provider_login", body={"provider_id": pid}, device_code=flag)
            assert r["error"] == "port_busy" and r["message"] == f"Port {port} is in use by another program", r
            assert r["device_code"] is offered, r
        code = app.send("provider_login", body={"provider_id": "chatgpt", "use_device_code": True})
        assert code.get("ok") is True and code["body"]["kind"] == "device" and code["body"]["device"]["user_code"]
    finally:
        for s in held:
            s.close()


SNAPSHOT = """
import asyncio, sys, uuid
from datetime import UTC, datetime, timedelta
from sqlalchemy.dialects.postgresql import insert
from keyconnect_api.db.models import QuotaSnapshot
from keyconnect_api.identity import store
async def main():
    at = datetime.now(UTC) - timedelta(seconds=int(sys.argv[2]))
    row = {"account_id": uuid.UUID(sys.argv[1]), "window": "5h", "used_pct": 30.0,
           "reset_at": datetime.now(UTC) + timedelta(hours=3), "source": "header", "observed_at": at}
    async with store.sessions()() as s, s.begin():
        await s.execute(insert(QuotaSnapshot).values(**row).on_conflict_do_update(
            index_elements=["account_id", "window"], set_={"observed_at": at, "used_pct": 30.0}))
    print("ok")
asyncio.run(main())
"""


def test_stale_usage_reads_unknown(app, person, clock):
    """12.16 (E451): own shared Claude account with a 5 h window; snapshot age 1h59m shows the percent left; at 2h01m
    the window is unknown and the row reads "Usage unknown, shared use paused" (the view's `usageUnknown`: sharing on
    and a window with `known: false`)."""
    acct = account(person, label="Claude Max")  # sharing on

    def row() -> dict:
        (a,) = [x for x in app.send("call", method="GET", path="/api/app/accounts")["body"] if x["id"] == acct]
        return a

    api_py(SNAPSHOT, acct, str(119 * 60))
    fresh = row()
    assert [(w["window"], w["known"]) for w in fresh["windows"]] == [("5h", True)]
    assert fresh["left_pct"] == 70 and fresh["sharing_enabled"] is True
    api_py(SNAPSHOT, acct, str(121 * 60))
    stale = row()
    assert [(w["window"], w["known"]) for w in stale["windows"]] == [("5h", False)]
    assert stale["sharing_enabled"] is True  # -> "Usage unknown, shared use paused"


def test_two_claude_accounts_names_plan_fee_and_the_same_identity(app, person, fo):  # noqa: F811
    """Accounts tab feedback (subscription-accounts "Account names", "Several accounts of one provider", "Plan fee
    from the detected plan"): two Claude logins of different identities give "Claude" and "Work"; the Max plan
    prices the fee at $100; the same identity again is refused naming the account; rename and the owner's fee."""
    fo.post("/_control/reset")
    for acct, tier in (("max-1", "default_claude_max_5x"), ("pro-1", "claude_pro_unknown_tier")):
        fo.post("/_control/plan", json={"account": acct, "answer": {"organization": {"rate_limit_tier": tier}}})

    def login(acct: str, **body) -> dict:
        app.start("provider_login", body={"provider_id": "claude", **body})
        url = app.event()["url"]
        approved = fo.post("/_control/approve", json={"authorize_url": url, "account": acct})
        page = httpx.get(approved.json()["redirect_url"], timeout=30)  # held until the server finished
        assert page.status_code == 200
        pages.append(page.text)
        return app.answer(timeout=60)

    pages: list[str] = []
    assert login("max-1")["body"]["status"] == "done"
    assert "Connected as &#39;Claude&#39;" in pages[-1] and "max-1@example.com" in pages[-1]
    assert login("pro-1", label="Work")["body"]["status"] == "done"
    again = login("max-1")["body"]  # the browser kept the claude.ai session of the first account
    assert again["status"] == "failed"
    assert again["message"].startswith(
        "This Claude account (max-1@example.com) is already connected as 'Claude'. To add another one, sign"
    )
    assert "Not connected" in pages[-1] and "(max-1@example.com) is already connected as &#39;Claude&#39;" in pages[-1]
    own = {a["label"]: a for a in app.send("call", method="GET", path="/api/app/accounts")["body"]}
    assert sorted(own) == ["Claude", "Work"]
    claude, work = own["Claude"], own["Work"]
    assert (claude["provider_name"], claude["plan_name"], float(claude["fee_usd"])) == ("Claude", "Max", 100)
    assert claude["provider_email"] == "max-1@example.com"
    assert (work["plan_name"], work["fee_usd"]) == (None, None)  # unknown plan: no fee
    r = app.send(
        "call", method="PATCH", path=f"/api/app/accounts/{claude['id']}", body={"label": "Home", "fee_usd": "90"}
    )
    assert r["ok"] is True and (r["body"]["label"], float(r["body"]["fee_usd"])) == ("Home", 90), r
    r = app.send("call", method="PATCH", path=f"/api/app/accounts/{work['id']}", body={"label": "home"})
    assert r["error"] == "http" and r["status"] == 409, r
