"""Admin-host gate: gate sign-in (role, second factor, 12 h sign-in age), 8 h host-scoped session,
`/internal/authz` re-checks, seat limit, blocked LiteLLM login paths, gate access log (L1).

Scenarios from tasks 10.17-10.21, 10.48, 5.10, 5.11, 5.70 (L1 halves).
"""

import time
from urllib.parse import parse_qs, urlparse

import pytest
from keyconnect_api.db import models
from keyconnect_api.security import sessions
from sqlalchemy import delete, select, update

GW, KA = "gateway.kc.test", "kcadmin.kc.test"  # KA: the removed Keycloak admin host (no gate any more)


async def seat(db, user_id: str, seated: bool = True) -> None:
    async with db() as s:
        await s.execute(
            update(models.User).where(models.User.id == user_id).values(litellm_user_id=user_id if seated else None)
        )
        await s.commit()


async def gate_sign_in(ws, client, keycloak, host=GW, sub="u-boss", rd="/ui", **claims):
    start = await client.get("/api/web/auth/gate/login", params={"rd": rd}, headers={"host": host})
    assert start.status_code == 302, start.text
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    claims.setdefault("acr", "mfa")
    claims.setdefault("auth_time", int(time.time()) - 3600)
    code, state = keycloak.authorize(start.headers["location"], sub, **claims)
    return await client.get(
        "/api/web/auth/gate/callback",
        params={"code": code, "state": state},
        headers={"host": host, "cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )


def authz_headers(host=GW, uri="/ui", method="GET", sid=None):
    h = {"x-forwarded-host": host, "x-forwarded-uri": uri, "x-forwarded-method": method}
    if sid:
        h["cookie"] = f"{sessions.GATE_COOKIE}={sid}"
    return h


async def test_gate_login_requests_second_factor_and_recent_sign_in(ws, client):
    """A browser the gate does not know asks for one check (level 1); the callback steps up to level 2 when the
    admin's recorded second check is due (8.3, test_websec_second_check.py)."""
    r = await client.get("/api/web/auth/gate/login", params={"rd": "/ui"}, headers={"host": GW})
    q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    assert q["client_id"] == "kc-gate" and q["max_age"] == "43200" and q["acr_values"] == "pwd"
    assert q["redirect_uri"] == f"https://{GW}/api/web/auth/gate/callback"
    assert (await client.get("/api/web/auth/gate/login", headers={"host": "kc.test"})).status_code == 404


@pytest.mark.parametrize(
    "admin,acr,age_h,status",
    [
        (True, "mfa", 11 + 59 / 60, 302),
        (True, "mfa", 12 + 1 / 60, 401),
        (True, "1", 1, "step"),
        (True, "pwd", 1, "step"),
        (True, "2", 1, 302),
        (True, "3", 1, 302),
        (True, None, 1, "step"),
        (False, "mfa", 1, 403),
    ],
)
async def test_admin_hosts_need_an_admin_session(ws, client, keycloak, db, admin, acr, age_h, status):
    """E198 (5.10) / E375 (10.18) / E3006 (10.48): role, second factor, last sign-in within 12 h; `acr` 1
    gets no session and is sent to Keycloak's second-factor step."""
    await ws.add_user(db, "u-boss", admin=admin)
    r = await gate_sign_in(ws, client, keycloak, acr=acr, auth_time=int(time.time() - age_h * 3600))
    c = ws.cookie_of(r, sessions.GATE_COOKIE)
    if status == "step":
        assert r.status_code == 302 and c is None, r.text
        q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
        assert q["client_id"] == "kc-gate" and q["acr_values"] == "mfa" and q["max_age"] == "43200"
        assert ws.cookie_of(r, sessions.LOGIN_COOKIE)
        return
    assert r.status_code == status, r.text
    if status == 302:
        assert r.headers["location"] == "/ui" and c and "secure" in c and "httponly" in c and "domain" not in c
    else:
        assert c is None


async def test_second_factor_step_answered_without_one_is_refused(ws, client, keycloak, db):
    """E3006 (10.48): the step-up sign-in still without a second factor -> 403, no loop, no session."""
    await ws.add_user(db, "u-boss", admin=True)
    step = await gate_sign_in(ws, client, keycloak, acr="1")
    login = ws.cookie_of(step, sessions.LOGIN_COOKIE)["value"]
    code, state = keycloak.authorize(step.headers["location"], "u-boss", acr="1", auth_time=int(time.time()))
    r = await client.get(
        "/api/web/auth/gate/callback",
        params={"code": code, "state": state},
        headers={"host": GW, "cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )
    assert r.status_code == 403 and ws.cookie_of(r, sessions.GATE_COOKIE) is None


async def test_authz_redirects_without_session_and_admits_with_one(ws, client, keycloak, db):
    await ws.add_user(db, "u-boss", admin=True)
    await seat(db, "u-boss")
    r = await client.get("/internal/authz", headers=authz_headers(uri="/ui/?page=keys"))
    assert r.status_code == 302
    assert r.headers["location"] == f"https://{GW}/api/web/auth/gate/login?rd=%2Fui%2F%3Fpage%3Dkeys"
    sid = ws.cookie_of(await gate_sign_in(ws, client, keycloak), sessions.GATE_COOKIE)["value"]
    r = await client.get("/internal/authz", headers=authz_headers(uri="/key/list?x=1", sid=sid))
    assert r.status_code == 200 and r.headers["x-keyconnect-user"] == "u-boss"
    async with db() as s:
        log = (await s.execute(select(models.GateAccessLog))).scalar_one()
    assert (log.user_id, log.host, log.method, log.path) == ("u-boss", GW, "GET", "/key/list")


async def test_only_litellms_ui_discovery_needs_no_session(ws, client):
    """Its admin UI reads it without cookies and refuses a redirect; nothing next to it opens with it."""
    path = "/litellm/.well-known/litellm-ui-config"
    r = await client.get("/internal/authz", headers=authz_headers(uri=path))
    assert r.status_code == 200 and "x-keyconnect-user" not in r.headers
    for uri in (path + "/", path + "?x=1", path + "/../../../key/list", "/litellm/.well-known/%6citellm-ui-config",
                "/litellm/.well-known/", "/litellm/key/list", path.upper()):  # fmt: skip
        assert (await client.get("/internal/authz", headers=authz_headers(uri=uri))).status_code in (302, 403), uri
    for method in ("POST", "HEAD", "PUT"):
        h = authz_headers(uri=path, method=method)
        assert (await client.get("/internal/authz", headers=h)).status_code in (302, 403), method


async def test_gate_session_is_host_scoped(ws, client, keycloak, db):
    """E377 (10.20): the gate session is only valid on its host; the former Keycloak admin host is no admin host
    (keyconnect-owns-membership 3.4) and a web session is no gate session."""
    await ws.add_user(db, "u-boss", admin=True)
    await seat(db, "u-boss")
    sid = ws.cookie_of(await gate_sign_in(ws, client, keycloak), sessions.GATE_COOKIE)["value"]
    assert (await client.get("/internal/authz", headers=authz_headers(KA, sid=sid))).status_code == 403
    assert (await client.get("/api/web/auth/gate/login", headers={"host": KA})).status_code == 404
    web = await ws.sign_in(client, keycloak, "u-boss")
    assert (await client.get("/internal/authz", headers=authz_headers(GW, sid=web))).status_code == 302


async def test_gate_session_lasts_eight_hours(ws, client, keycloak, db, clock):
    """E199 (5.11) / E376 (10.19): 7 h 59 m served, 8 h 1 m redirected to sign in."""
    await ws.add_user(db, "u-boss", admin=True)
    await seat(db, "u-boss")
    sid = ws.cookie_of(await gate_sign_in(ws, client, keycloak), sessions.GATE_COOKIE)["value"]
    await clock.advance(7 * 3600 + 59 * 60)
    assert (await client.get("/internal/authz", headers=authz_headers(sid=sid))).status_code == 200
    await clock.advance(2 * 60)
    assert (await client.get("/internal/authz", headers=authz_headers(sid=sid))).status_code == 302


async def test_role_and_seat_rechecked_on_every_request(ws, client, keycloak, db, caplog):
    """X133 (5.75): an unseated admin is refused on the gateway host, and the refusal is logged."""
    await ws.add_user(db, "u-boss", admin=True)
    sid = ws.cookie_of(await gate_sign_in(ws, client, keycloak), sessions.GATE_COOKIE)["value"]
    r = await client.get("/internal/authz", headers=authz_headers(sid=sid))
    assert r.status_code == 403 and r.json()["error"]["message"] == "LiteLLM admin seats are full"
    assert any("u-boss" in m and "LiteLLM admin seats are full" in m for m in caplog.messages)
    await seat(db, "u-boss")
    assert (await client.get("/internal/authz", headers=authz_headers(sid=sid))).status_code == 200
    async with db() as s:
        await s.execute(delete(models.Role).where(models.Role.user_id == "u-boss"))  # role removed in KeyConnect
        await s.commit()
    assert (await client.get("/internal/authz", headers=authz_headers(sid=sid))).status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/login",
        "/v2/login",
        "/v3/login",
        "/v3/login/exchange",
        "/fallback/login",
        "/onboarding/get_token",
        "/sso/cli/start",
        "/sso/debug/login",
        "/sso/saml/login",
        # security review 14.2 L2: percent-encoding, case and slash variants that LiteLLM decodes to a login route
        "/%6cogin",
        "/%256cogin",
        "/%73so/debug/login",
        "/LOGIN",
        "/v2//login",
        "/login?next=/ui",
    ],
)
async def test_litellm_non_sso_logins_blocked_at_the_gate(ws, client, keycloak, db, path):
    """X128 (5.70) / E378 (10.21): with a gate session, LiteLLM password and master-key logins are refused."""
    await ws.add_user(db, "u-boss", admin=True)
    await seat(db, "u-boss")
    sid = ws.cookie_of(await gate_sign_in(ws, client, keycloak), sessions.GATE_COOKIE)["value"]
    assert (
        await client.get("/internal/authz", headers=authz_headers(uri=path, method="POST", sid=sid))
    ).status_code == 403
    ok = await client.get("/internal/authz", headers=authz_headers(uri="/sso/key/generate", sid=sid))
    assert ok.status_code == 200


async def test_main_host_is_never_admitted(client):
    for host in ("kc.test", "evil.example", ""):
        assert (await client.get("/internal/authz", headers=authz_headers(host))).status_code == 403


# change group-admins-and-admin-plugin (design D10/D11): KeyConnect-owned LiteLLM writes are refused at the gate,
# whatever edge calls it (bundled Caddy, nginx, Traefik). Paths from LiteLLM 1.116.0's OpenAPI.
REFUSED_WRITES = [
    ("POST", "/key/generate"),
    ("POST", "/key/update"),
    ("POST", "/key/service-account/generate"),
    ("POST", "/key/sk-abc/regenerate"),
    ("POST", "/team/new"),
    ("PATCH", "/team/t-1"),
    ("POST", "/team/member_add"),
    ("POST", "/user/new"),
    ("POST", "/user/bulk_update"),
    ("POST", "/management/v1/users/bulk"),
    ("POST", "/budget/new"),
    ("POST", "/access_group/new"),
    ("PUT", "/v1/access_group/ag-1"),
    ("POST", "/v1/unified_access_group"),
    ("PATCH", "/scim/v2/Users/u-1"),
    ("POST", "/model/new"),
    ("POST", "/model/delete"),
    ("POST", "/model/block"),
    ("PATCH", "/update/ui_settings"),
    ("PATCH", "/update/sso_settings"),
    # normalisation: encoded, case and slash variants LiteLLM decodes to a refused route;
    # unknown methods count as writes
    ("POST", "/%6bey/generate"),
    ("POST", "/KEY/generate"),
    ("POST", "//team//new"),
    ("POST", "/key/generate/"),
    ("PROPFIND", "/key/generate"),
    # dot segments resolved by the gate itself (an operator's own edge may not refuse them)
    ("POST", "/./key/generate"),
    ("POST", "/ui/../key/generate"),
    ("POST", "/ui/%2e%2e/team/new"),
    ("POST", "/model/update/../../key/generate"),
]
ALLOWED = [
    ("GET", "/key/list"),
    ("GET", "/team/list"),
    ("POST", "/key/health"),  # a read sent as POST
    ("POST", "/budget/info"),  # a read sent as POST
    ("POST", "/model/update"),  # admin pause through kc_status (litellm-admin "Admin disables an account")
    ("PATCH", "/model/kc-acct-1/update"),
    ("POST", "/guardrails"),  # LiteLLM-owned, guarded by reconcile
    ("POST", "/v1/mcp/server"),
    ("PATCH", "/update/ui_theme_settings"),
    ("GET", "/ui/"),
    ("HEAD", "/team/new"),
    ("OPTIONS", "/key/generate"),
    # Moyai is left alone (not gated): reconcile blocks the key its quick connect would create
    ("POST", "/moyai/connect/exchange"),
    ("GET", "/ui/moyai/"),
]


async def _seated_gate(ws, client, keycloak, db):
    await ws.add_user(db, "u-boss", admin=True)
    await seat(db, "u-boss")
    return ws.cookie_of(await gate_sign_in(ws, client, keycloak), sessions.GATE_COOKIE)["value"]


@pytest.mark.parametrize(("method", "path"), REFUSED_WRITES)
async def test_keyconnect_owned_writes_refused_on_the_gateway_host(ws, client, keycloak, db, caplog, method, path):
    sid = await _seated_gate(ws, client, keycloak, db)
    r = await client.get("/internal/authz", headers=authz_headers(uri=path, method=method, sid=sid))
    assert r.status_code == 403, (method, path)
    assert "X-KeyConnect-User" not in r.headers
    assert r.json()["error"]["message"] == "Managed by KeyConnect: change this in the KeyConnect workspace"
    assert any("u-boss" in m and "refused" in m and method in m for m in caplog.messages)


async def test_refused_write_is_audited_for_the_drift_page(ws, client, keycloak, db):
    """admin-plugin "Drift and alerts page": each refusal is an append-only audit row (actor, method, path)."""
    from keyconnect_api.db.models import AuditEvent
    from sqlalchemy import select

    sid = await _seated_gate(ws, client, keycloak, db)
    r = await client.get("/internal/authz", headers=authz_headers(uri="/key/update?x=1", method="POST", sid=sid))
    assert r.status_code == 403
    async with db() as session:
        rows = (await session.execute(select(AuditEvent).where(AuditEvent.action == "gate.refused"))).scalars().all()
    assert [(a.actor, a.source, a.after) for a in rows] == [
        ("u-boss", "litellm-admin", {"method": "POST", "path": "/key/update"})
    ]


@pytest.mark.parametrize(("method", "path"), ALLOWED)
async def test_reads_and_litellm_owned_writes_pass_the_gate(ws, client, keycloak, db, method, path):
    sid = await _seated_gate(ws, client, keycloak, db)
    r = await client.get("/internal/authz", headers=authz_headers(uri=path, method=method, sid=sid))
    assert r.status_code == 200, (method, path)


@pytest.mark.parametrize("missing", ["x-forwarded-method", "x-forwarded-uri"])
async def test_gate_fails_closed_without_method_or_uri(ws, client, keycloak, db, missing):
    """An edge that does not send the method or URI cannot have writes waved through as GET /."""
    sid = await _seated_gate(ws, client, keycloak, db)
    h = authz_headers(uri="/key/generate", method="POST", sid=sid)
    del h[missing]
    assert (await client.get("/internal/authz", headers=h)).status_code == 403
