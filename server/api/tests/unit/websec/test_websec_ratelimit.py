"""Rate limits (L1): sign-in per IP, KeyConnect API per user, key creation per user; limits from settings.

Scenarios from tasks 10.43-10.46 (L1 halves).
"""

import httpx
from keyconnect_api.app import create_app


async def test_signin_limit_per_ip_window_starts_at_first_attempt(ws, client, clock):
    """E3002 (10.44): 10 in 60 s pass, 11th at 59 s gets 429 + Retry-After, 12th at 61 s passes."""
    for _ in range(10):
        assert (await client.get("/api/web/auth/login")).status_code == 302
    await clock.advance(59)
    r = await client.get("/api/web/auth/login")
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= 1
    assert r.json()["error"]["type"] == "keyconnect_rate_limited"
    await clock.advance(2)
    assert (await client.get("/api/web/auth/login")).status_code == 302


async def test_api_limit_is_per_user_not_per_ip(ws, client, keycloak, db):
    """E3003 (10.45): ana's 121st call in a minute gets 429; ben behind the same IP still gets 200."""
    await ws.add_user(db)
    await ws.add_user(db, "u-ben")
    ana = await ws.sign_in(client, keycloak)
    ben = await ws.sign_in(client, keycloak, "u-ben")
    for _ in range(120):
        assert (await client.get("/api/web/me", headers=ws.web(ana))).status_code == 200
    r = await client.get("/api/web/me", headers=ws.web(ana))
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert (await client.get("/api/web/me", headers=ws.web(ben))).status_code == 200


async def test_desktop_calls_count_per_user(ws, client, keycloak, db):
    await ws.add_user(db)
    h = {"Authorization": f"Bearer {keycloak.access_token('u-ana', 'kc-desktop')}", "X-KeyConnect-App": "1.0.0"}
    codes = [(await client.get("/api/app/me", headers=h)).status_code for _ in range(121)]
    assert codes[:120] == [200] * 120 and codes[120] == 429


async def test_key_creation_limit_from_config(ws, keycloak, db, rt, clock):
    """E3004 (10.46): the configured 3/hour; the 4th creation gets 429 before the handler runs."""
    import dataclasses

    from keyconnect_api.security import runtime

    runtime.set_runtime(dataclasses.replace(rt, settings=dataclasses.replace(rt.settings, ratelimit_keys_per_hour=3)))
    app = create_app(web_dist="/nonexistent")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url=ws.ORIGIN) as c:
        await ws.add_user(db)
        sid = await ws.sign_in(c, keycloak)
        csrf = (await c.get("/api/web/me", headers=ws.web(sid))).json()["csrf_token"]
        codes = [
            (await c.post("/api/web/keys", headers=ws.web(sid, csrf), json={"name": f"k{i}"})).status_code
            for i in range(4)
        ]
        assert 429 not in codes[:3] and codes[3] == 429
        await clock.advance(3601)
        assert (await c.post("/api/web/keys", headers=ws.web(sid, csrf), json={"name": "k5"})).status_code != 429
