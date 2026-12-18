"""Join page sign-up (group-administration "New person joins"): `/api/web/auth/login?create=1` opens Keycloak's
sign-up page (`prompt=create`); the return path stays a same-site path (the join page uses the fixed `/join`)."""

from urllib.parse import parse_qs, urlparse


async def test_login_with_create_opens_the_sign_up_page(client):
    r = await client.get("/api/web/auth/login", params={"return_to": "/join", "create": "1"})
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["prompt"] == ["create"]


async def test_login_without_create_has_no_prompt(client):
    r = await client.get("/api/web/auth/login", params={"return_to": "/join"})
    assert "prompt" not in parse_qs(urlparse(r.headers["location"]).query)
