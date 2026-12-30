"""Admins' second check once per period (group-admins-and-admin-plugin 8.3, web-security "Admins confirm a second check
once per period", release-deployment "Second factor level at the gate"), L1.

One check signs anyone in; only realm admins have a second check, on the LiteLLM admin host. KeyConnect records it
(`users.second_check_at`, written on each `acr` 2 gate sign-in, KeyConnect clock) and asks Keycloak for level 2
(`acr_values=mfa`) only when the record is older than `KEYCONNECT_ADMIN_CHECK_DAYS`; else level 1 (`pwd`).
"""

import logging
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from keyconnect_api import mail
from keyconnect_api.db import models
from keyconnect_api.routes import web_auth
from keyconnect_api.security import gate, sessions
from sqlalchemy import select, update

GW = "gateway.kc.test"
DAY = 86400


def query(location: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(location).query).items()}


async def start(client, cookies: str = ""):
    h = {"host": GW}
    if cookies:
        h["cookie"] = cookies
    r = await client.get("/api/web/auth/gate/login", params={"rd": "/ui"}, headers=h)
    assert r.status_code == 302, r.text
    return r


async def finish(ws, client, keycloak, r, sub="u-boss", acr="pwd", **claims):
    login = ws.cookie_of(r, sessions.LOGIN_COOKIE)["value"]
    claims.setdefault("auth_time", int(time.time()) - 60)
    code, state = keycloak.authorize(r.headers["location"], sub, acr=acr, **claims)
    return await client.get(
        "/api/web/auth/gate/callback",
        params={"code": code, "state": state},
        headers={"host": GW, "cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )


async def sign_in(ws, client, keycloak, sub="u-boss", acr="pwd", cookies=""):
    return await finish(ws, client, keycloak, await start(client, cookies), sub, acr)


async def record_of(db, user_id="u-boss"):
    async with db() as s:
        return (await s.get(models.User, user_id)).second_check_at


async def set_record(db, when, user_id="u-boss"):
    async with db() as s:
        await s.execute(update(models.User).where(models.User.id == user_id).values(second_check_at=when))
        await s.commit()


async def now_dt(rt) -> datetime:
    return datetime.fromtimestamp(await rt.now(), UTC)


@pytest.fixture
async def boss(ws, db):
    await ws.add_user(db, "u-boss", admin=True)
    async with db() as s:  # a LiteLLM admin seat, so /internal/authz admits the session
        await s.execute(update(models.User).where(models.User.id == "u-boss").values(litellm_user_id="u-boss"))
        await s.commit()
    return "u-boss"


@pytest.fixture
def sent(monkeypatch):
    out: list[dict] = []

    async def send(settings, to, subject, body):  # mail.send's contract: one address (str), True when sent
        assert isinstance(to, str)
        out.append({"to": to, "subject": subject, "body": body})
        return True

    monkeypatch.setattr(mail, "configured", lambda settings: True)
    monkeypatch.setattr(mail, "send", send)
    return out


async def test_unknown_browser_asks_level_1(client):
    q = query((await start(client)).headers["location"])
    assert q["acr_values"] == "pwd" and q["max_age"] == "43200" and q["client_id"] == "kc-gate"


async def test_level_2_sign_in_is_recorded_and_opens_the_gate(ws, client, keycloak, db, rt, boss, clock):
    await clock.advance(5 * DAY)
    r = await sign_in(ws, client, keycloak, acr="mfa")
    assert r.status_code == 302 and r.headers["location"] == "/ui" and ws.cookie_of(r, sessions.GATE_COOKIE)
    assert abs((await record_of(db) - await now_dt(rt)).total_seconds()) < 5


async def test_no_record_password_sign_in_steps_up_once(ws, client, keycloak, db, boss):
    r = await sign_in(ws, client, keycloak, acr="pwd")
    assert r.status_code == 302 and ws.cookie_of(r, sessions.GATE_COOKIE) is None
    assert query(r.headers["location"])["acr_values"] == "mfa"
    again = await finish(ws, client, keycloak, r, acr="pwd")  # the step-up came back without a second check
    assert again.status_code == 403 and ws.cookie_of(again, sessions.GATE_COOKIE) is None
    assert await record_of(db) is None


async def test_password_sign_in_within_the_period_asks_no_code(ws, client, keycloak, db, rt, boss):
    ten_days = await now_dt(rt) - timedelta(days=10)
    await set_record(db, ten_days)
    r = await sign_in(ws, client, keycloak, acr="pwd")  # e.g. a new browser: no second check requested or needed
    assert r.status_code == 302 and r.headers["location"] == "/ui" and ws.cookie_of(r, sessions.GATE_COOKIE)
    assert await record_of(db) == ten_days  # only level-2 sign-ins write the record


async def test_after_the_period_one_code_again(ws, client, keycloak, db, rt, boss, clock):
    await sign_in(ws, client, keycloak, acr="mfa")
    await clock.advance(29 * DAY + 23 * 3600)
    assert ws.cookie_of(await sign_in(ws, client, keycloak, acr="pwd"), sessions.GATE_COOKIE)
    await clock.advance(2 * 3600)  # 30 days and 1 hour
    r = await sign_in(ws, client, keycloak, acr="pwd")
    assert ws.cookie_of(r, sessions.GATE_COOKIE) is None and query(r.headers["location"])["acr_values"] == "mfa"
    done = await finish(ws, client, keycloak, r, acr="mfa")
    assert ws.cookie_of(done, sessions.GATE_COOKIE)
    assert abs((await record_of(db) - await now_dt(rt)).total_seconds()) < 5


async def test_known_browser_asks_the_level_the_record_needs(ws, client, keycloak, db, boss, clock):
    """The gate's OIDC start sends `acr_values` by record age when the browser signed in to the gate before (a signed
    hint cookie names the admin), so a passkey or a code is asked in the first round, not after a step-up."""
    first = await sign_in(ws, client, keycloak, acr="mfa")
    hint = ws.cookie_of(first, web_auth.GATE_HINT_COOKIE)
    assert hint and "httponly" in hint and "secure" in hint and int(hint["max-age"]) >= 90 * DAY
    cookies = f"{web_auth.GATE_HINT_COOKIE}={hint['value']}"
    assert query((await start(client, cookies)).headers["location"])["acr_values"] == "pwd"
    await clock.advance(31 * DAY)
    assert query((await start(client, cookies)).headers["location"])["acr_values"] == "mfa"
    forged = f"{web_auth.GATE_HINT_COOKIE}=u-boss.AAAA"
    assert query((await start(client, forged)).headers["location"])["acr_values"] == "pwd"


async def test_authz_accepts_level_1_only_while_the_record_is_within_the_period(ws, client, keycloak, db, rt, boss):
    await set_record(db, await now_dt(rt) - timedelta(days=10))
    pwd = ws.cookie_of(await sign_in(ws, client, keycloak, acr="pwd"), sessions.GATE_COOKIE)["value"]
    mfa = ws.cookie_of(await sign_in(ws, client, keycloak, acr="mfa"), sessions.GATE_COOKIE)["value"]
    headers = {"x-forwarded-host": GW, "x-forwarded-uri": "/ui", "x-forwarded-method": "GET"}
    for sid in (pwd, mfa):
        r = await client.get("/internal/authz", headers={**headers, "cookie": f"{sessions.GATE_COOKIE}={sid}"})
        assert r.status_code == 200, r.text
    await set_record(db, await now_dt(rt) - timedelta(days=31))  # e.g. a session opened just before the period ended
    r = await client.get("/internal/authz", headers={**headers, "cookie": f"{sessions.GATE_COOKIE}={pwd}"})
    assert r.status_code == 302 and "/api/web/auth/gate/login" in r.headers["location"]
    r = await client.get("/internal/authz", headers={**headers, "cookie": f"{sessions.GATE_COOKIE}={mfa}"})
    assert r.status_code == 200


@pytest.mark.parametrize(("raw", "days"), [(None, 30), ("7", 7), ("0", 1), ("365", 90)])
def test_period_setting_default_and_bounds(monkeypatch, raw, days):
    from keyconnect_api import settings as settings_mod

    env = {} if raw is None else {"KEYCONNECT_ADMIN_CHECK_DAYS": raw}
    assert gate.check_period_s(settings_mod.load(env)) == days * DAY


async def test_member_and_group_admin_get_no_second_check(ws, client, keycloak, db):
    """Members and group admins have no second check: a level-1 gate sign-in is refused at once, never stepped up."""
    await ws.add_user(db, "u-ana")
    r = await sign_in(ws, client, keycloak, sub="u-ana", acr="pwd")
    assert r.status_code == 403 and ws.cookie_of(r, sessions.GATE_COOKIE) is None


def otp(cred_id: str, created: datetime) -> dict:
    return {"id": cred_id, "type": "otp", "createdDate": int(created.timestamp() * 1000), "userLabel": "Phone"}


async def test_new_second_check_emails_every_other_realm_admin_and_is_audited(ws, client, keycloak, db, rt, boss, sent):
    """Recovery ("Lost second check"): an admin who set up a new authenticator or passkey since their last recorded
    check is announced to every other active realm admin by email, and audited."""
    await ws.add_user(db, "u-cara", admin=True, name="Cara")
    await ws.add_user(db, "u-dev", admin=True, name="Dev", enabled=False)  # suspended: not told
    await ws.add_user(db, "u-ana", name="Ana")  # member: not told
    async with db() as s:
        await s.execute(update(models.User).where(models.User.id == "u-boss").values(display_name="Boss"))
        await s.commit()
    last = await now_dt(rt) - timedelta(days=40)
    await set_record(db, last)
    keycloak.credentials["u-boss"] = [
        {"id": "pw", "type": "password", "createdDate": int(time.time() * 1000)},
        otp("old", last - timedelta(days=100)),
        otp("cred-7f3a", await now_dt(rt) - timedelta(minutes=3)),
    ]
    r = await sign_in(ws, client, keycloak, acr="mfa")
    assert ws.cookie_of(r, sessions.GATE_COOKIE)
    assert [m["to"] for m in sent] == ["u-cara@example.com"]
    assert sent[0]["subject"] == "Boss set up a new second check"
    assert "gateway.kc.test" in sent[0]["body"] and "cred-7f3a" not in sent[0]["body"]  # no credential ids
    async with db() as s:
        rows = await s.execute(select(models.AuditEvent).where(models.AuditEvent.action == "second_check.set_up"))
        row = rows.scalar_one()
    assert (row.actor, row.source, row.object_id) == ("u-boss", "gate", "u-boss")
    assert row.after == {"kinds": ["otp"], "told": 1}

    sent.clear()  # the next level-2 sign-in sees nothing new
    await sign_in(ws, client, keycloak, acr="mfa")
    assert sent == []


async def test_first_second_check_is_announced_but_old_ones_are_not(ws, client, keycloak, db, rt, boss, sent):
    await ws.add_user(db, "u-cara", admin=True)
    keycloak.credentials["u-boss"] = [otp("before", await now_dt(rt) - timedelta(days=3))]
    await sign_in(ws, client, keycloak, acr="mfa")  # no record yet: older than the 12 h sign-in age = existing check
    assert sent == []
    await set_record(db, None)
    keycloak.credentials["u-boss"].append(otp("fresh", await now_dt(rt) - timedelta(minutes=1)))
    await sign_in(ws, client, keycloak, acr="mfa")
    assert len(sent) == 1


async def test_without_mail_the_notice_is_audited_and_logged(ws, client, keycloak, db, rt, boss, monkeypatch, caplog):
    await ws.add_user(db, "u-cara", admin=True)
    monkeypatch.setattr(mail, "configured", lambda settings: False)
    keycloak.credentials["u-boss"] = [otp("fresh", await now_dt(rt))]
    with caplog.at_level(logging.WARNING, logger="keyconnect.gate"):
        r = await sign_in(ws, client, keycloak, acr="mfa")
    assert ws.cookie_of(r, sessions.GATE_COOKIE)
    assert "no mail server" in caplog.text and "u-boss" in caplog.text
    async with db() as s:
        row = await s.execute(select(models.AuditEvent).where(models.AuditEvent.action == "second_check.set_up"))
        assert row.scalar_one().after == {"kinds": ["otp"], "told": 0}


async def test_keycloak_failure_never_blocks_the_sign_in(ws, client, keycloak, db, boss, sent, caplog):
    keycloak.credentials_down = True
    r = await sign_in(ws, client, keycloak, acr="mfa")
    assert ws.cookie_of(r, sessions.GATE_COOKIE) and sent == []
    assert "second check" in caplog.text
