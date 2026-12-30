"""BFF sign-in, session cookie, CSRF, timeouts, single-flight refresh, logout and back-channel logout (L1).

Scenarios from tasks 10.1, 10.6, 10.7, 10.15, 10.25, 10.26, 10.28, 10.29, 10.67, 10.78, 10.79 (L1 halves; the L2
halves run against the stack in tests/integration/test_websec_*.py).
"""

import asyncio
import dataclasses
import time
from urllib.parse import parse_qs, urlparse

import pytest
from keyconnect_api.db import async_url, models
from keyconnect_api.security import sessions
from keyconnect_plugin.ledger import keys
from sqlalchemy import select, update


async def test_login_redirects_to_keycloak_with_pkce_and_sets_lax_login_cookie(ws, client):
    r = await client.get("/api/web/auth/login", params={"return_to": "/metrics/cost"})
    assert r.status_code == 302
    url = urlparse(r.headers["location"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{ws.ISSUER}/protocol/openid-connect/auth"
    assert q["client_id"] == "kc-web" and q["code_challenge_method"] == "S256" and q["code_challenge"]
    assert q["redirect_uri"] == f"{ws.ORIGIN}/api/web/auth/callback" and q["state"] and q["nonce"]
    c = ws.cookie_of(r, sessions.LOGIN_COOKIE)
    assert c and c["samesite"].lower() == "lax" and c["max-age"] == "600" and c["path"] == "/"
    assert "secure" in c and "httponly" in c


async def test_two_tabs_of_one_browser_both_finish_sign_in(ws, client, keycloak, db):
    """Two tabs start sign-in; Keycloak's login page reloads the other tab once one finishes. Each tab's
    transaction is its own (keyed by state), both bound to the browser's one login cookie: neither cancels the other."""
    await ws.add_user(db)
    a = await client.get("/api/web/auth/login", params={"return_to": "/metrics/cost"})
    login = ws.cookie_of(a, sessions.LOGIN_COOKIE)["value"]
    b = await client.get("/api/web/auth/login", headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"})
    assert ws.cookie_of(b, sessions.LOGIN_COOKIE)["value"] == login  # same browser binding, not replaced
    for start, target, last in ((b, "/metrics", False), (a, "/metrics/cost", True)):
        # an SSO sign-in (not fresh): no passkey offer in between
        code, state = keycloak.authorize(start.headers["location"], "u-ana", auth_time=int(time.time()) - 600)
        done = await client.get(
            "/api/web/auth/callback",
            params={"code": code, "state": state},
            headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}", "sec-fetch-mode": "navigate"},
        )
        assert done.status_code == 302 and done.headers["location"] == target
        assert ws.cookie_of(done, sessions.SESSION_COOKIE)
        cleared = ws.cookie_of(done, sessions.LOGIN_COOKIE)
        # kept while the other tab's sign-in is pending; cleared with the last one
        assert (cleared is not None and cleared["max-age"] == "0") if last else cleared is None


async def test_another_browsers_login_cookie_cannot_finish_the_sign_in(ws, client, keycloak, db):
    await ws.add_user(db)
    start = await client.get("/api/web/auth/login")
    client.cookies.clear()  # a second browser: no login cookie yet
    other = ws.cookie_of(await client.get("/api/web/auth/login"), sessions.LOGIN_COOKIE)["value"]
    assert other != ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    client.cookies.clear()
    code, state = keycloak.authorize(start.headers["location"], "u-ana")
    r = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={other}"},
    )
    assert r.status_code == 401 and ws.cookie_of(r, sessions.SESSION_COOKIE) is None


async def test_return_to_must_be_a_same_site_path(ws, client, keycloak, db, redis):
    for bad in ("https://evil.example/", "//evil.example/x", "/\\evil.example"):
        r = await client.get("/api/web/auth/login", params={"return_to": bad})
        txn = ws.cookie_of(r, sessions.LOGIN_COOKIE)["value"]
        state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
        assert await redis.hget(keys.api_login_txn(txn_id=f"{txn}.{state}"), "return_to") == "/metrics"


async def test_callback_sets_strict_session_cookie_and_no_token_reaches_the_browser(ws, client, keycloak, db):
    await ws.add_user(db)
    start = await client.get("/api/web/auth/login", params={"return_to": "/metrics/cost"})
    code, state = keycloak.authorize(start.headers["location"], "u-ana")
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    done = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )
    assert done.status_code == 302 and done.headers["location"] == "/metrics/cost"
    s = ws.cookie_of(done, sessions.SESSION_COOKIE)
    assert s and s["samesite"].lower() == "strict" and "secure" in s and "httponly" in s and s["path"] == "/"
    assert ws.cookie_of(done, sessions.LOGIN_COOKIE)["max-age"] == "0"  # no other sign-in pending: cleared
    everything = done.headers.get("location", "") + str(done.headers.get_list("set-cookie")) + done.text
    assert "eyJ" not in everything  # no JWT anywhere the browser sees
    async with db() as session:
        row = (await session.execute(select(models.WebSession))).scalar_one()
    assert row.kind == "web" and row.user_id == "u-ana" and b"eyJ" not in row.token_blob  # sealed at rest
    assert row.id_hash != s["value"]


async def test_me_returns_user_group_and_csrf_token(ws, client, keycloak, db):
    await ws.add_user(db, name="Ana Lee")
    sid = await ws.sign_in(client, keycloak)
    r = await client.get("/api/web/me", headers=ws.web(sid))
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["user_id"] == "u-ana" and me["name"] == "Ana Lee" and me["email"] == "u-ana@example.com"
    assert me["group"] == {"id": "g-platform", "name": "platform"} and me["group_state"] == "one"
    assert me["is_admin"] is False and me["groups"] is None and me["open_asks"] == 0 and me["csrf_token"]


async def test_me_lists_groups_for_admins_only(ws, client, keycloak, db):
    await ws.add_user(db, "u-ben", group="g-data", admin=True)
    await ws.add_user(db, "u-ana", group="g-platform")
    sid = await ws.sign_in(client, keycloak, "u-ben")
    me = (await client.get("/api/web/me", headers=ws.web(sid))).json()
    assert me["is_admin"] and me["groups"] == [
        {"id": "g-data", "name": "data"},
        {"id": "g-platform", "name": "platform"},
    ]


async def test_no_session_is_401(ws, client):
    assert (await client.get("/api/web/me")).status_code == 401
    assert (await client.get("/api/web/me", headers=ws.web("forged"))).status_code == 401


async def test_callback_without_login_cookie_is_401_and_sets_no_session(ws, client, keycloak, db):
    """E363 (10.6): a valid session cookie but no `__Host-kc-login` cookie."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    r = await client.get("/api/web/auth/callback", params={"code": "x", "state": "y"}, headers=ws.web(sid))
    assert r.status_code == 401 and ws.cookie_of(r, sessions.SESSION_COOKIE) is None


async def test_browser_without_login_cookie_starts_the_sign_in_again(ws, client, keycloak, db):
    """X317 (10.66): a browser navigation reaches the callback without `__Host-kc-login`: no session; the sign-in
    starts over on Keycloak's login form (`prompt=login`, so a cookie-blocking browser cannot loop)."""
    await ws.add_user(db)
    nav = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html"}
    r = await client.get("/api/web/auth/callback", params={"code": "x", "state": "y"}, headers=nav)
    assert r.status_code == 302 and ws.cookie_of(r, sessions.SESSION_COOKIE) is None
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["prompt"] == ["login"] and q["client_id"] == ["kc-web"]
    assert ws.cookie_of(r, sessions.LOGIN_COOKIE) is not None
    assert "code=x" not in r.headers["location"]


async def test_sign_in_restart_is_rate_limited_per_ip(ws, client, rt):
    """Security review 14.2 M3: the anonymous restart path shares the `signin` limit (10 per minute per IP)."""
    nav = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html"}
    codes = []
    for _ in range(11):
        client.cookies.clear()  # an attacker sends no login cookie (one would consume its record)
        codes.append((await client.get("/api/web/auth/callback", params={"state": "x"}, headers=nav)).status_code)
    assert codes == [302] * 10 + [429]
    assert len(await rt.redis.keys("kc:api:logintxn:*")) == 10


async def test_login_records_are_bounded_across_ips(ws, client, rt):
    """Security review 14.2 M3: at most `ratelimit_logins_per_10min` login records start per 10 minutes, whatever
    the client IP, so anonymous sign-in starts cannot grow redis-kc (which holds the ledger) without bound."""
    rt.settings = dataclasses.replace(rt.settings, ratelimit_logins_per_10min=3)
    nav = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html"}
    codes = []
    for i in range(4):
        client.cookies.clear()
        h = nav | {"X-Forwarded-For": f"203.0.113.{i}"}  # trusted only from the proxy: ClientIP ignores it here
        codes.append((await client.get("/api/web/auth/callback", params={"state": "x"}, headers=h)).status_code)
    codes.append((await client.get("/api/web/auth/login")).status_code)
    assert codes == [302, 302, 302, 429, 429]
    assert len(await rt.redis.keys("kc:api:logintxn:*")) == 3


async def test_callback_replay_and_foreign_state_fail(ws, client, keycloak, db):
    """E383 (10.26): replaying code C, or a state S' != S, issues no session cookie."""
    await ws.add_user(db)
    start = await client.get("/api/web/auth/login")
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    code, state = keycloak.authorize(start.headers["location"], "u-ana")
    h = {"cookie": f"{sessions.LOGIN_COOKIE}={login}"}
    assert (
        await client.get("/api/web/auth/callback", params={"code": code, "state": state}, headers=h)
    ).status_code == 302
    replay = await client.get("/api/web/auth/callback", params={"code": code, "state": state}, headers=h)
    assert replay.status_code == 401 and ws.cookie_of(replay, sessions.SESSION_COOKIE) is None

    start = await client.get("/api/web/auth/login")
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    code, _ = keycloak.authorize(start.headers["location"], "u-ana")
    other = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": "S-prime"},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )
    assert other.status_code == 401 and ws.cookie_of(other, sessions.SESSION_COOKIE) is None


async def test_login_transaction_lives_ten_minutes(ws, client, keycloak, db, clock):
    """E382 (10.25): callback at 9 m 59 s works, at 10 m 1 s fails."""
    await ws.add_user(db)

    async def attempt(after_s: float):
        start = await client.get("/api/web/auth/login")
        login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
        code, state = keycloak.authorize(start.headers["location"], "u-ana")
        await clock.advance(after_s)
        return await client.get(
            "/api/web/auth/callback",
            params={"code": code, "state": state},
            headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"},
        )

    ok = await attempt(9 * 60 + 59)
    assert ok.status_code == 302 and ws.cookie_of(ok, sessions.SESSION_COOKIE)
    late = await attempt(10 * 60 + 1)
    assert late.status_code == 401 and ws.cookie_of(late, sessions.SESSION_COOKIE) is None


async def test_missing_pkce_verifier_creates_no_session(ws, client, keycloak, db, redis):
    """Missing PKCE rejected: the code is redeemed with a verifier that does not match the challenge."""
    await ws.add_user(db)
    start = await client.get("/api/web/auth/login")
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    code, state = keycloak.authorize(start.headers["location"], "u-ana")
    await redis.hset(keys.api_login_txn(txn_id=f"{login}.{state}"), "verifier", "wrong")
    r = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )
    assert r.status_code == 401 and ws.cookie_of(r, sessions.SESSION_COOKIE) is None


ID_TOKEN_CASES = {
    "nonce": {"claims": {"nonce": "another-sign-in"}},
    "aud": {"claims": {"aud": "kc-other"}},
    "azp": {"claims": {"aud": ["kc-web", "kc-other"], "azp": "kc-other"}},
    "iss": {"claims": {"iss": "https://evil.example/auth/realms/keyconnect"}},
    "expired": {"claims": {"exp": time.time() - 1}},
    "issued in the future": {"claims": {"iat": time.time() + 3600}},
    "no sub": {"claims": {"sub": None}},
    "alg none": {"alg": "none"},
    "alg HS256": {"alg": "HS256"},
    "unknown kid": {"kid": "k-unknown"},
    "at_hash": {"claims": {"at_hash": "AAAAAAAAAAAAAAAAAAAAAA"}},
}


@pytest.mark.parametrize("case", list(ID_TOKEN_CASES))
async def test_id_token_checks(ws, client, keycloak, db, redis, case):
    """E3021 (10.85): every ID-token check (Authlib `CodeIDToken` over a realm-signed RS256 JWS) refuses the
    sign-in with one generic 401; the login record is used up either way."""
    await ws.add_user(db)
    bad = ID_TOKEN_CASES[case]
    keycloak.id_alg, keycloak.id_kid = bad.get("alg", "RS256"), bad.get("kid")
    start = await client.get("/api/web/auth/login")
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    code, state = keycloak.authorize(start.headers["location"], "u-ana")
    keycloak.codes[code]["claims"].update(bad.get("claims", {}))
    r = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )
    assert r.status_code == 401, (case, r.text)
    assert r.json()["error"]["message"] == "Sign-in failed, please try again"
    assert ws.cookie_of(r, sessions.SESSION_COOKIE) is None
    assert not await redis.exists(keys.api_login_txn(txn_id=f"{login}.{state}"))
    async with db() as s:
        assert (await s.execute(select(models.WebSession))).first() is None


async def test_valid_id_token_with_at_hash_signs_in(ws, client, keycloak, db):
    """E3021 (10.85) valid row: Keycloak's real claims (at_hash of the access token, aud = azp) pass."""
    await ws.add_user(db)
    assert await ws.sign_in(client, keycloak)


async def test_csrf_needed_on_changes_and_foreign_token_refused(ws, client, keycloak, db):
    """E364 (10.7): GET without CSRF 200; POST/DELETE with another session's CSRF 403."""
    await ws.add_user(db)
    await ws.add_user(db, "u-ben")
    mine = await ws.sign_in(client, keycloak)
    other = await ws.sign_in(client, keycloak, "u-ben")
    foreign = (await client.get("/api/web/me", headers=ws.web(other))).json()["csrf_token"]
    assert (await client.get("/api/web/me", headers=ws.web(mine))).status_code == 200
    r = await client.post("/api/web/auth/logout", headers=ws.web(mine, foreign))
    assert r.status_code == 403 and r.json()["error"]["type"] == "keyconnect_csrf"
    r = await client.delete("/api/web/devices/00000000-0000-0000-0000-000000000001", headers=ws.web(mine, foreign))
    assert r.status_code == 403
    assert (await client.post("/api/web/auth/logout", headers=ws.web(mine))).status_code == 403  # no token
    assert (await client.get("/api/web/me", headers=ws.web(mine))).status_code == 200  # still signed in


async def test_idle_timer_resets_on_use(ws, client, keycloak, db, clock):
    """E385 (10.28): requests 7 h 59 m apart keep the session; E381 (10.24): 8 h 1 m idle ends it."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    for _ in range(2):
        await clock.advance(7 * 3600 + 59 * 60)
        assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 200
    await clock.advance(8 * 3600 + 60)
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401


async def test_absolute_timeout_thirty_days(ws, client, keycloak, db, clock):
    """E386 (10.29): constant use; 29 d 23 h 59 m answers 200, 30 d 0 h 1 m answers 401."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    step = 7 * 3600
    elapsed = 0
    target = 30 * 86400 - 60
    while elapsed + step < target:
        await clock.advance(step)
        elapsed += step
        assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 200
    await clock.advance(target - elapsed)
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 200
    await clock.advance(120)
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401


async def test_parallel_requests_at_expiry_refresh_once(ws, client, keycloak, db, clock):
    """Parallel requests at expiry: 5 requests, one refresh, all succeed."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    await clock.advance(301)
    keycloak.refresh_delay = 0.3
    results = await asyncio.gather(*(client.get("/api/web/me", headers=ws.web(sid)) for _ in range(5)))
    assert [r.status_code for r in results] == [200] * 5
    assert keycloak.refresh_calls == 1


async def test_waiters_hold_no_db_connection_during_the_refresh(ws, client, keycloak, db, clock, rt, pg_url):
    """P309 (10.56): more parallel requests than pooled connections at expiry: the waiters must not hold a
    connection while the lock holder needs one to store the new tokens."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    await clock.advance(301)
    keycloak.refresh_delay = 0.3
    engine = create_async_engine(async_url(pg_url), pool_size=2, max_overflow=0, pool_timeout=5)
    rt.db_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        results = await asyncio.gather(*(client.get("/api/web/me", headers=ws.web(sid)) for _ in range(6)))
    finally:
        await engine.dispose()
    assert [r.status_code for r in results] == [200] * 6
    assert keycloak.refresh_calls == 1


async def test_refresh_rejected_ends_the_session(ws, client, keycloak, db, clock):
    """X318 (10.67): the rotated-away refresh token was replayed; Keycloak ended the session."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    keycloak.ended.update(s for s, _ in keycloak.refresh_ok.values())
    await clock.advance(301)
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401


async def test_dead_lock_holder_gives_one_retryable_503_then_recovers(ws, client, keycloak, db, clock, redis, rt):
    """X329 (10.78): a holder died after taking the lock; the waiter re-reads once after expiry, answers 503."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    await clock.advance(301)
    await redis.set(keys.api_session_lock(session_id=sessions.id_hash(rt, sid)), "dead", px=3000)
    t0 = time.monotonic()
    r = await client.get("/api/web/me", headers=ws.web(sid))
    assert r.status_code == 503 and r.headers["retry-after"] and 2 < time.monotonic() - t0 < 15
    assert keycloak.refresh_calls == 0
    r = await client.get("/api/web/me", headers=ws.web(sid))
    assert r.status_code == 200 and keycloak.refresh_calls == 1


async def test_waiter_reads_the_holders_fresh_token(ws, client, keycloak, db, clock):
    """X330 (10.79): token endpoint slow for the holder; one refresh, both requests 200."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    await clock.advance(301)
    keycloak.refresh_delay = 1.0
    a, b = await asyncio.gather(
        client.get("/api/web/me", headers=ws.web(sid)), client.get("/api/web/me", headers=ws.web(sid))
    )
    assert (a.status_code, b.status_code) == (200, 200) and keycloak.refresh_calls == 1


async def test_logout_ends_both_sessions_and_clears_cookie(ws, client, keycloak, db):
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    csrf = (await client.get("/api/web/me", headers=ws.web(sid))).json()["csrf_token"]
    r = await client.post("/api/web/auth/logout", headers=ws.web(sid, csrf))
    assert r.status_code == 200
    url = r.json()["end_session_url"]
    assert url.startswith(f"{ws.ISSUER}/protocol/openid-connect/logout?") and "token" not in url
    assert ws.cookie_of(r, sessions.SESSION_COOKIE)["max-age"] == "0"
    assert keycloak.ended  # Keycloak browser session ended
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401


async def test_backchannel_logout_validates_the_token(ws, client, keycloak, db):
    """E372 (10.15): wrong aud, wrong iss, alg none rejected; the valid token ends the session."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    async with db() as s:
        kc_sid = (await s.execute(select(models.WebSession.keycloak_sid))).scalar_one()
    base = {
        "iss": ws.ISSUER,
        "sub": "u-ana",
        "aud": "kc-web",
        "sid": kc_sid,
        "iat": int(time.time()),
        "jti": "j",
        "events": {"http://schemas.openid.net/event/backchannel-logout": {}},
    }
    bad = [
        keycloak.sign({**base, "aud": "kc-other"}),
        keycloak.sign({**base, "iss": "https://evil.example/auth/realms/keyconnect"}),
        keycloak.sign(base, alg="none"),
        keycloak.sign({**base, "events": {}}),
        # security review 14.2 L3: stale (captured, replayed later) or undated tokens
        keycloak.sign({**base, "iat": int(time.time()) - 600}),
        keycloak.sign({k: v for k, v in base.items() if k != "iat"}),
        keycloak.sign({k: v for k, v in base.items() if k != "jti"}),  # 14.2 L3: jti required (replay check)
    ]
    for token in bad:
        r = await client.post("/api/keycloak/backchannel-logout", data={"logout_token": token})
        assert r.status_code == 400
        assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 200
    r = await client.post("/api/keycloak/backchannel-logout", data={"logout_token": keycloak.sign(base)})
    assert r.status_code == 200
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401


async def test_backchannel_logout_token_replay_is_refused(ws, client, keycloak, db, redis):
    """Security review 14.2 L3: a logout token's `jti` is accepted once (`kc:api:logoutjti:{jti}`, SET NX EX 300);
    the same token posted again is 400 and ends nothing."""
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    async with db() as s:
        kc_sid = (await s.execute(select(models.WebSession.keycloak_sid))).scalar_one()
    token = keycloak.sign(
        {
            "iss": ws.ISSUER,
            "sub": "u-ana",
            "aud": "kc-web",
            "sid": kc_sid,
            "iat": int(time.time()),
            "jti": "jti-replay-1",
            "events": {"http://schemas.openid.net/event/backchannel-logout": {}},
        }
    )
    assert (await client.post("/api/keycloak/backchannel-logout", data={"logout_token": token})).status_code == 200
    key = keys.api_logout_jti(jti="jti-replay-1")
    assert await redis.exists(key) and 0 < await redis.ttl(key) <= 300
    sid2 = await ws.sign_in(client, keycloak)  # a new session that happens to carry the same Keycloak sid
    async with db() as s:
        await s.execute(update(models.WebSession).values(keycloak_sid=kc_sid))
        await s.commit()
    r2 = await client.post("/api/keycloak/backchannel-logout", data={"logout_token": token})
    assert r2.status_code == 400
    assert (await client.get("/api/web/me", headers=ws.web(sid2))).status_code == 200
    assert (await client.get("/api/web/me", headers=ws.web(sid))).status_code == 401


async def test_first_sign_in_creates_the_user_without_a_group(ws, client, keycloak, db):
    """membership "Users are created at first sign-in" (D3): the record comes from `sub`, the verified email and the
    name; no group, no role; the web client gets "You need an invite"."""
    start = await client.get("/api/web/auth/login")
    code, state = keycloak.authorize(
        start.headers["location"], "u-lea", email="lea@example.com", email_verified=True, name="Lea Park"
    )
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    done = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )
    sid = ws.cookie_of(done, sessions.SESSION_COOKIE)["value"]
    me = (await client.get("/api/web/me", headers=ws.web(sid))).json()
    assert (me["user_id"], me["email"], me["name"], me["group"], me["is_admin"]) == (
        "u-lea",
        "lea@example.com",
        "Lea Park",
        None,
        False,
    )
    r = await client.get("/api/web/accounts", headers=ws.web(sid))
    assert r.status_code == 403
    assert (
        r.json()["error"]["message"] == "You need an invite to join KeyConnect. Ask a group admin for an invite link."
    )


async def test_unverified_email_is_shown_but_marked(ws, client, keycloak, db):
    await ws.add_user(db, "u-eve")
    sid = await _sign_in_with(ws, client, keycloak, "u-eve", email="eve@example.com", email_verified=False)
    assert (await client.get("/api/web/me", headers=ws.web(sid))).json()["email"] == "eve@example.com"
    async with db() as s:
        from keyconnect_api.db.models import User

        assert (await s.get(User, "u-eve")).email_verified is False


async def test_email_changed_in_keycloak_keeps_the_user(ws, client, keycloak, db):
    await ws.add_user(db)
    sid = await _sign_in_with(ws, client, keycloak, "u-ana", email="ana.new@example.com", email_verified=True)
    me = (await client.get("/api/web/me", headers=ws.web(sid))).json()
    assert (me["user_id"], me["email"], me["group"]["id"]) == ("u-ana", "ana.new@example.com", "g-platform")


async def _sign_in_with(ws, client, keycloak, sub, **claims):
    start = await client.get("/api/web/auth/login")
    code, state = keycloak.authorize(start.headers["location"], sub, **claims)
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    done = await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}"},
    )
    return ws.cookie_of(done, sessions.SESSION_COOKIE)["value"]


async def test_suspended_user_signs_in_and_sees_access_suspended(ws, client, keycloak, db):
    """membership "Suspension": Keycloak still signs them in; KeyConnect answers "Your access is suspended"."""
    await ws.add_user(db, enabled=False)
    sid = await ws.sign_in(client, keycloak)
    r = await client.get("/api/web/me", headers=ws.web(sid))
    assert r.status_code == 403 and r.json()["error"] == {
        "type": "keyconnect_suspended",
        "message": "Your access is suspended",
        "code": 403,
    }


def test_authlib_hooks_overridden_by_oidc_client_still_exist():
    """`security.oidc._Client` overrides Authlib's two HTTP hooks; fail loudly if an Authlib upgrade renames them,
    changes their parameters or stops calling them (the base would then post synchronously on our async client)."""
    import inspect

    from authlib.oauth2.client import OAuth2Client
    from keyconnect_api.security.oidc import _Client

    for hook, params in {
        "_fetch_token": ["self", "url", "body", "headers", "auth", "method"],
        "_refresh_token": ["self", "url", "refresh_token", "body", "headers", "auth"],
    }.items():
        assert list(inspect.signature(getattr(OAuth2Client, hook)).parameters)[: len(params)] == params, hook
        assert getattr(_Client, hook) is not getattr(OAuth2Client, hook)
    assert "self._fetch_token(" in inspect.getsource(OAuth2Client.fetch_token)
    assert "self._refresh_token(" in inspect.getsource(OAuth2Client.refresh_token)
    for used in ("create_authorization_url", "parse_response_token", "client_auth"):
        assert callable(getattr(OAuth2Client, used, None)), used


# --- Passkeys: Keycloak offers a passkey after a fresh browser sign-in (application-initiated action) ---

PASSKEY_OFFER = "webauthn-register-passwordless:skip_if_exists"
NAV = {"sec-fetch-mode": "navigate"}


async def _callback(client, keycloak, ws, start, **claims):
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    code, state = keycloak.authorize(start.headers["location"], "u-ana", **claims)
    return await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}", **NAV},
    )


async def test_fresh_browser_sign_in_is_offered_a_passkey_then_signed_in(ws, client, keycloak, db):
    """A password sign-in just now (auth_time fresh) in a browser: back to Keycloak with the skippable AIA
    `webauthn-register-passwordless:skip_if_exists` (skipped at once for a user who has a passkey; "Not now" returns
    `kc_action_status=cancelled`); no session until that second callback, which signs in to `return_to`."""
    await ws.add_user(db)
    start = await client.get("/api/web/auth/login", params={"return_to": "/metrics/cost"})
    offer = await _callback(client, keycloak, ws, start)
    assert offer.status_code == 302 and ws.cookie_of(offer, sessions.SESSION_COOKIE) is None
    q = {k: v[0] for k, v in parse_qs(urlparse(offer.headers["location"]).query).items()}
    assert q["kc_action"] == PASSKEY_OFFER and q["client_id"] == "kc-web" and "prompt" not in q
    done = await _callback(client, keycloak, ws, offer)  # "Not now" or registered: Keycloak returns a code
    assert done.status_code == 302 and done.headers["location"] == "/metrics/cost"
    assert ws.cookie_of(done, sessions.SESSION_COOKIE)


async def test_the_passkey_offer_comes_at_most_once_in_30_days_per_person(ws, client, keycloak, db, redis):
    """After an offer ("Not now", or the tab was closed) the person's sign-ins show none for 30 days, in any browser;
    then it comes again."""
    await ws.add_user(db)

    async def offered() -> bool:
        start = await client.get("/api/web/auth/login")
        r = await _callback(client, keycloak, ws, start)
        return "kc_action=" in r.headers["location"]

    assert await offered()
    assert not await offered()
    key = "kc:api:passkeyoffered:u-ana"
    assert 30 * 86400 - 60 < await redis.ttl(key) <= 30 * 86400
    await redis.delete(key)  # 30 days later
    assert await offered()


async def test_sso_sign_in_and_scripted_clients_get_no_passkey_offer(ws, client, keycloak, db):
    """No offer on a silent SSO sign-in (Keycloak would ask for the password again before the action: its
    max_auth_age is 5 minutes) nor outside a browser navigation (only a browser can register a passkey)."""
    await ws.add_user(db)
    start = await client.get("/api/web/auth/login")
    sso = await _callback(client, keycloak, ws, start, auth_time=int(time.time()) - 600)
    assert sso.status_code == 302 and sso.headers["location"] == "/metrics"
    assert ws.cookie_of(sso, sessions.SESSION_COOKIE)
    assert await ws.sign_in(client, keycloak)  # no Sec-Fetch-Mode: signed in at once


async def test_a_new_person_is_offered_a_passkey_right_after_the_sign_up(ws, client, keycloak, db):
    """First sign-in (no record yet): the realm's registration flow records level 1, so Keycloak does not ask for the
    password they just chose; "Not now" or registered lands them on the page they came from."""
    start = await client.get("/api/web/auth/login", params={"return_to": "/join", "create": "1"})
    offer = await _callback(client, keycloak, ws, start)
    assert offer.status_code == 302 and ws.cookie_of(offer, sessions.SESSION_COOKIE) is None
    q = {k: v[0] for k, v in parse_qs(urlparse(offer.headers["location"]).query).items()}
    assert q["kc_action"] == PASSKEY_OFFER and "prompt" not in q
    done = await _callback(client, keycloak, ws, offer)
    assert done.status_code == 302 and done.headers["location"] == "/join"
    assert ws.cookie_of(done, sessions.SESSION_COOKIE)


async def test_silent_sign_in_right_after_another_sign_in_gets_no_passkey_offer(ws, client, keycloak, db):
    """The Keycloak session was signed in to seconds before the web client's login started (e.g. at the gateway
    host's gate): the web client's sign-in is silent, so no offer (Keycloak would also ask for a second factor
    again before the action)."""
    await ws.add_user(db)
    earlier = int(time.time()) - 5
    start = await client.get("/api/web/auth/login")
    sso = await _callback(client, keycloak, ws, start, auth_time=earlier)
    assert sso.status_code == 302 and sso.headers["location"] == "/metrics"
    assert ws.cookie_of(sso, sessions.SESSION_COOKIE)


@pytest.mark.parametrize(("kind", "down"), [("otp", False), ("webauthn-passwordless", False), ("otp", True)])
async def test_no_passkey_offer_for_a_user_with_an_authenticator_app_or_a_passkey(ws, client, keycloak, db, kind, down):
    """Keycloak asks for level 2 before the action for a user who has a code or a passkey, and looks at
    `skip_if_exists` only after that: the offer would ask a realm admin for a code in the web client (8.3) and someone
    who just used their passkey for the passkey again. They are signed in at once; the menu's "Add a passkey" stays.
    Credentials unreadable: no offer either."""
    await ws.add_user(db)
    keycloak.credentials["u-ana"] = [{"id": "c1", "type": kind, "createdDate": 0}, {"id": "c2", "type": "password"}]
    keycloak.credentials_down = down
    start = await client.get("/api/web/auth/login", params={"return_to": "/metrics/cost"})
    done = await _callback(client, keycloak, ws, start)
    assert done.status_code == 302 and done.headers["location"] == "/metrics/cost"
    assert ws.cookie_of(done, sessions.SESSION_COOKIE)


async def test_add_a_passkey_starts_the_registration_action(ws, client, keycloak, db):
    """The web client's "Add a passkey" (`/api/web/auth/passkey`): Keycloak's registration action (not skipped for a
    user who has one: a second passkey; Keycloak re-asks for the sign-in if it is older than 5 minutes); the callback
    signs in without offering again."""
    await ws.add_user(db)
    start = await client.get("/api/web/auth/passkey", params={"return_to": "/api-access"})
    register = await _callback(client, keycloak, ws, start, auth_time=int(time.time()) - 600)  # silent: who is there
    q = {k: v[0] for k, v in parse_qs(urlparse(register.headers["location"]).query).items()}
    assert register.status_code == 302 and q["kc_action"] == "webauthn-register-passwordless"
    done = await _callback(client, keycloak, ws, register)
    assert done.status_code == 302 and done.headers["location"] == "/api-access"
    assert ws.cookie_of(done, sessions.SESSION_COOKIE)


# --- Another person's Keycloak session in the same browser (easy-first-sign-in D7) ---


async def _as(client, keycloak, ws, start, user, **claims):
    login = ws.cookie_of(start, sessions.LOGIN_COOKIE)["value"]
    code, state = keycloak.authorize(start.headers["location"], user, **claims)
    return await client.get(
        "/api/web/auth/callback",
        params={"code": code, "state": state},
        headers={"cookie": f"{sessions.LOGIN_COOKIE}={login}", **NAV},
    )


@pytest.mark.parametrize("ended", [True, False])
async def test_a_silent_sign_in_as_somebody_else_asks_instead_of_switching(ws, client, keycloak, db, ended):
    """Ben's website session ended (or still runs) and Keycloak's browser session is Nora's (she signed in through the
    desktop app): no session for Nora; Keycloak's form asks. A sign-in on that form counts, whoever does it."""
    await ws.add_user(db, "u-ben")
    await ws.add_user(db, "u-nora")
    sid = await ws.sign_in(client, keycloak, "u-ben")
    if ended:
        async with db() as s:
            await s.execute(update(models.WebSession).values(revoked_at=sessions.dt(time.time())))
            await s.commit()
    start = await client.get("/api/web/auth/login", params={"return_to": "/api-access"}, headers=ws.web(sid))
    ask = await _as(client, keycloak, ws, start, "u-nora", auth_time=int(time.time()) - 600)
    q = {k: v[0] for k, v in parse_qs(urlparse(ask.headers["location"]).query).items()}
    assert ask.status_code == 302 and q["prompt"] == "login"
    assert ws.cookie_of(ask, sessions.SESSION_COOKIE) is None
    done = await _as(client, keycloak, ws, ask, "u-nora")  # she typed her password: her choice
    while "kc_action=" in done.headers["location"]:
        done = await _as(client, keycloak, ws, done, "u-nora")
    assert done.headers["location"] == "/api-access" and ws.cookie_of(done, sessions.SESSION_COOKIE)


async def test_a_silent_sign_in_as_the_same_person_stays_silent(ws, client, keycloak, db):
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    start = await client.get("/api/web/auth/login", headers=ws.web(sid))
    done = await _as(client, keycloak, ws, start, "u-ana", auth_time=int(time.time()) - 600)
    assert done.headers["location"] == "/metrics" and ws.cookie_of(done, sessions.SESSION_COOKIE)


async def test_add_a_passkey_never_reaches_another_persons_registration(ws, client, keycloak, db):
    """Ben clicks "Add a passkey" while Keycloak's browser session is Nora's: Keycloak's form asks, no registration (it
    would put Ben's fingerprint on Nora's account). Another person at the registration's own callback asks as well."""
    await ws.add_user(db, "u-ben")
    await ws.add_user(db, "u-nora")
    sid = await ws.sign_in(client, keycloak, "u-ben")
    start = await client.get("/api/web/auth/passkey", headers=ws.web(sid))
    assert "kc_action=" not in start.headers["location"]  # who is there comes first
    ask = await _as(client, keycloak, ws, start, "u-nora", auth_time=int(time.time()) - 600)
    assert "prompt=login" in ask.headers["location"] and "kc_action=" not in ask.headers["location"]
    start = await client.get("/api/web/auth/passkey", headers=ws.web(sid))
    register = await _as(client, keycloak, ws, start, "u-ben", auth_time=int(time.time()) - 600)
    assert "kc_action=" in register.headers["location"]
    late = await _as(client, keycloak, ws, register, "u-nora", auth_time=int(time.time()) - 600)
    assert "prompt=login" in late.headers["location"] and ws.cookie_of(late, sessions.SESSION_COOKIE) is None
