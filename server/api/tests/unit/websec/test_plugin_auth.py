"""KeyConnect plugin authentication (admin-plugin "Plugin requests are authenticated by gate, claim and
membership", design D8; task 6.1): manifest, claim exchange, plugin session cookie, CSRF on writes."""

from keyconnect_api.db import models
from sqlalchemy import delete


async def admin(ws, db, uid="u-boss", name="Ben"):
    await ws.add_user(db, uid, admin=True, name=name)


async def test_manifest_on_the_admin_host_only(client, pl):
    r = await client.get("/kc-plugin/api/plugin-manifest", headers={"host": pl.GW})
    assert r.status_code == 200
    assert r.json()["name"] == "keyconnect" and r.json()["display_name"] == "KeyConnect"
    assert (await client.get("/kc-plugin/api/plugin-manifest", headers={"host": "kc.test"})).status_code == 404


async def test_claim_accepted_sets_a_strict_plugin_session(ws, client, keycloak, db, pl):
    """Scenario "Claim accepted": the page APIs answer for Ben."""
    await admin(ws, db)
    gate = await pl.gate_session(client, keycloak)
    pc = pl.Client(client, gate)
    r = await client.post(
        "/kc-plugin/api/plugin-auth", json={"session_claim": pl.claim("u-boss")}, headers=pc.headers()
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user_id"] == "u-boss" and body["name"] == "Ben" and body["csrf"]
    c = ws.cookie_of(r, pl.COOKIE)
    assert c and "httponly" in c and "secure" in c and c["samesite"].lower() == "strict"
    assert c["path"] == "/kc-plugin/" and "domain" not in c
    pc.session, pc.csrf = c["value"], body["csrf"]
    me = await pc.get("/me")
    assert me.status_code == 200 and me.json()["user_id"] == "u-boss" and me.json()["name"] == "Ben"
    assert me.json()["web_origin"] == "https://kc.test"  # Usage opens the web client's metrics


async def test_expired_claim_refused(ws, client, keycloak, db, pl):
    await admin(ws, db)
    pc = pl.Client(client, await pl.gate_session(client, keycloak))
    r = await client.post(
        "/kc-plugin/api/plugin-auth", json={"session_claim": pl.claim("u-boss", exp_in=-1)}, headers=pc.headers()
    )
    assert r.status_code == 401 and ws.cookie_of(r, pl.COOKIE) is None


async def test_claim_for_another_plugin_refused(ws, client, keycloak, db, pl):
    await admin(ws, db)
    pc = pl.Client(client, await pl.gate_session(client, keycloak))
    for bad in (pl.claim("u-boss", plugin="reports"), pl.claim("u-boss", salt=b"other-salt"), "garbage"):
        r = await client.post("/kc-plugin/api/plugin-auth", json={"session_claim": bad}, headers=pc.headers())
        assert r.status_code == 401 and ws.cookie_of(r, pl.COOKIE) is None


async def test_claim_for_another_user_refused(ws, client, keycloak, db, pl):
    """Scenario "Claim for another user": Ben's gate session posts Ana's valid claim."""
    await admin(ws, db)
    await admin(ws, db, "u-ana", "Ana")
    pc = pl.Client(client, await pl.gate_session(client, keycloak))
    r = await client.post("/kc-plugin/api/plugin-auth", json={"session_claim": pl.claim("u-ana")}, headers=pc.headers())
    assert r.status_code == 401 and ws.cookie_of(r, pl.COOKIE) is None


async def test_no_gate_session_no_exchange(ws, client, db, pl):
    await admin(ws, db)
    r = await client.post(
        "/kc-plugin/api/plugin-auth", json={"session_claim": pl.claim("u-boss")}, headers={"host": pl.GW}
    )
    assert r.status_code == 401


async def test_no_plugin_session_refused(ws, client, keycloak, db, pl):
    """Scenario "No plugin session"."""
    await admin(ws, db)
    pc = pl.Client(client, await pl.gate_session(client, keycloak))
    assert (await pc.get("/me")).status_code == 401
    pc.session = "forged"
    assert (await pc.get("/me")).status_code == 401


async def test_plugin_session_bound_to_its_gate_session(ws, client, keycloak, db, pl):
    """A plain link to /kc-plugin/ with another gate session does nothing: the plugin session names its gate."""
    await admin(ws, db)
    pc = await pl.login(client, keycloak)
    pc.gate = await pl.gate_session(client, keycloak)
    assert (await pc.get("/me")).status_code == 401


async def test_role_removed_answers_403(ws, client, keycloak, db, pl):
    """Scenario "Role removed": the next plugin request answers 403 (records re-checked every request)."""
    await admin(ws, db)
    pc = await pl.login(client, keycloak)
    async with db() as s:
        await s.execute(delete(models.Role).where(models.Role.user_id == "u-boss"))
        await s.commit()
    assert (await pc.get("/me")).status_code == 403


async def test_member_claim_refused(ws, client, keycloak, db, pl):
    """LiteLLM's `proxy_admin` role in the claim is not trusted: the membership records decide."""
    await ws.add_user(db, "u-bob", admin=False)
    # a member cannot even hold a gate session; a claim alone gets nothing
    r = await client.post(
        "/kc-plugin/api/plugin-auth", json={"session_claim": pl.claim("u-bob")}, headers={"host": pl.GW}
    )
    assert r.status_code == 401


async def test_writes_need_the_csrf_token(ws, client, keycloak, db, pl):
    """Writes need the CSRF token held in the frame's memory (D8)."""
    await admin(ws, db)
    pc = await pl.login(client, keycloak)
    r = await pc.send("POST", "/groups", {"name": "research"}, csrf=False)
    assert r.status_code == 403
    pc.csrf = "wrong"
    assert (await pc.send("POST", "/groups", {"name": "research"})).status_code == 403


async def test_two_tabs_of_one_admin_both_save(ws, client, keycloak, db, pl):
    """A second tab replaces the plugin cookie of the browser; the first tab's CSRF token must keep working."""
    await admin(ws, db)
    one = await pl.login(client, keycloak)
    r = await client.post(
        "/kc-plugin/api/plugin-auth", json={"session_claim": pl.claim("u-boss")}, headers=one.headers()
    )
    first, one.session = one.session, ws.cookie_of(r, "kc-plugin")["value"]  # one cookie jar, two tabs
    assert one.session != first
    assert (await one.send("PUT", "/invite-link-max", {"days": 7})).status_code == 200
    one.csrf = r.json()["csrf"]
    assert (await one.send("PUT", "/invite-link-max", {"days": 14})).status_code == 200


async def test_csrf_token_of_another_sign_in_is_refused(ws, client, keycloak, db, pl):
    await admin(ws, db)
    old = await pl.login(client, keycloak)
    new = await pl.login(client, keycloak)
    new.csrf = old.csrf
    assert (await new.send("PUT", "/invite-link-max", {"days": 7})).status_code == 403


async def test_fresh_gate_sign_in_asks_keycloak_for_a_new_sign_in(client, pl):
    """Temporary-password actions send the admin through `fresh=1`: Keycloak `max_age=0` (admin-plugin 8.10)."""
    from urllib.parse import parse_qs, urlparse

    r = await client.get("/api/web/auth/gate/login", params={"rd": "/ui/", "fresh": "1"}, headers={"host": pl.GW})
    q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    assert q["max_age"] == "0"
