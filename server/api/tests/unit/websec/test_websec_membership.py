"""Authorization from KeyConnect's membership records on every request (keyconnect-owns-membership 1.3, web-security
"Authorization is checked on every request from KeyConnect's records"): web, desktop and gate read the records,
never token claims or Keycloak; no home group = "You need an invite"; suspended = "Your access is suspended"."""

import pytest
from keyconnect_api.db import models
from keyconnect_api.errors import NEED_INVITE
from keyconnect_api.security import sessions
from sqlalchemy import delete

from .test_websec_app import bearer
from .test_websec_gate import GW, authz_headers, gate_sign_in

DESKTOP = "kc-desktop"


async def _app(client, keycloak, sub, path="/api/app/me", **claims):
    return await client.get(path, headers=bearer(keycloak.access_token(sub, DESKTOP, **claims)))


async def test_group_and_role_claims_in_the_token_are_ignored(ws, client, keycloak, db):
    """membership "Group claim in a token ignored" + identity "Admin role granted in Keycloak"."""
    await ws.add_user(db)  # member of g-platform, no role
    r = await _app(
        client,
        keycloak,
        "u-ana",
        groups=["/data"],
        realm_access={"roles": ["keyconnect-admin", "keyconnect-group-admin"]},
    )
    assert r.status_code == 200 and r.json()["group"]["id"] == "g-platform"
    sid = await ws.sign_in(client, keycloak)
    r = await client.get("/api/web/kpi/overview", headers=ws.web(sid), params={"scope": "all"})
    assert r.status_code == 403  # the "All groups" scope needs the KeyConnect role


@pytest.mark.parametrize("path", ["/api/app/accounts", "/api/app/group/accounts"])
async def test_desktop_first_sight_creates_the_user_without_a_group(ws, client, keycloak, db, path):
    """A desktop-only person (no web sign-in yet) is created from the token; group-scoped routes say "You need an
    invite"."""
    r = await _app(client, keycloak, "u-new", path, email="new@example.com", email_verified=True, name="New Person")
    assert r.status_code == 403 and r.json()["error"]["message"] == NEED_INVITE
    async with db() as s:
        u = await s.get(models.User, "u-new")
    assert (u.email, u.display_name, u.status) == ("new@example.com", "New Person", "active")


@pytest.mark.parametrize("route", ["/api/web/me", "/api/web/keys", "/api/web/kpi/overview"])
async def test_suspended_user_refused_on_the_web(ws, client, keycloak, db, route):
    await ws.add_user(db, enabled=False)
    sid = await ws.sign_in(client, keycloak)
    r = await client.get(route, headers=ws.web(sid))
    assert r.status_code == 403 and r.json()["error"]["message"] == "Your access is suspended"


async def test_suspended_user_refused_on_the_desktop(ws, client, keycloak, db):
    await ws.add_user(db, enabled=False)
    r = await _app(client, keycloak, "u-ana")
    assert r.status_code == 403 and r.json()["error"]["type"] == "keyconnect_suspended"


async def test_suspended_admin_refused_by_the_gate(ws, client, keycloak, db):
    """D5: the gate refuses a suspended admin at once, also with a gate session made before the suspension."""
    await ws.add_user(db, "u-boss", admin=True)
    async with db() as s:
        (await s.get(models.User, "u-boss")).litellm_user_id = "u-boss"  # seated
        await s.commit()
    sid = ws.cookie_of(await gate_sign_in(ws, client, keycloak), sessions.GATE_COOKIE)["value"]
    assert (await client.get("/internal/authz", headers=authz_headers(GW, sid=sid))).status_code == 200
    async with db() as s:
        (await s.get(models.User, "u-boss")).status = "suspended"
        await s.commit()
    r = await client.get("/internal/authz", headers=authz_headers(GW, sid=sid))
    assert r.status_code == 403 and r.json()["error"]["message"] == "Your access is suspended"


async def test_role_removed_in_keyconnect_applies_on_the_next_request(ws, client, keycloak, db):
    """membership "Admin role granted" (and removed): the next request reads the records."""
    await ws.add_user(db, admin=True)
    sid = await ws.sign_in(client, keycloak)
    assert (await client.get("/api/web/me", headers=ws.web(sid))).json()["is_admin"] is True
    async with db() as s:
        await s.execute(delete(models.Role).where(models.Role.user_id == "u-ana"))
        await s.commit()
    assert (await client.get("/api/web/me", headers=ws.web(sid))).json()["is_admin"] is False


async def test_suspension_ends_web_gate_and_desktop_sessions(ws, client, keycloak, db, rt):
    """D5 / membership "Leaver suspended": KeyConnect sessions end, every desktop offline session is deleted in
    Keycloak through kc-sessions and the device marked revoked; the event stream is told."""
    from keyconnect_api.security import devices

    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    async with db() as s:
        s.add(models.Device(user_id="u-ana", keycloak_session_id="kcs-laptop", label="laptop"))
        s.add(models.Device(user_id="u-ana", keycloak_session_id="kcs-old", label="old", revoked_at=models.func.now()))
        await s.commit()
    await devices.end_user(rt, "u-ana")
    assert keycloak.deleted_offline == ["kcs-laptop"]
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401
    r = await client.get("/api/app/me", headers=bearer(keycloak.access_token("u-ana", DESKTOP, sid="kcs-laptop")))
    assert r.status_code == 401


async def test_gate_sign_in_creates_the_user_and_refuses_a_member(ws, client, keycloak, db):
    """D3: the gate callback is an OIDC sign-in too: the record is created; without the admin role it answers 403."""
    r = await gate_sign_in(ws, client, keycloak, sub="u-first", email="first@example.com", email_verified=True)
    assert r.status_code == 403 and r.json()["error"]["message"] == "Admin sites are for KeyConnect admins only"
    async with db() as s:
        assert (await s.get(models.User, "u-first")).email == "first@example.com"
