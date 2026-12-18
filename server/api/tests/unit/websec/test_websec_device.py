"""Device sign-in for tools (group-admins-and-admin-plugin 9.6, D23; pi-provider-package "Device sign-in creates a
named API key", "Device approval resists phishing", "Device codes are single-use and hard to guess"), L1.

`POST /api/device/start|poll` are public (rate-limited per address); the approval runs in the browser class
(`/api/web/device/*`: web session, CSRF on every write). Codes are random, single-use, 10 minutes, stored hashed.
The key is issued on the first poll after the approval, through the API access page's key path (seam
`device.issue_key`), and returned once.
"""

import re
from types import SimpleNamespace

import pytest
from keyconnect_api.db import models
from keyconnect_api.routes import device
from sqlalchemy import select

USER_CODE = re.compile(r"^[BCDFGHJKLMNPQRSTVWXZ]{4}-[BCDFGHJKLMNPQRSTVWXZ]{4}$")


@pytest.fixture
def issued(monkeypatch):
    out: list[dict] = []

    async def issue_key(*, user_id, group_id, name, source):
        out.append({"user_id": user_id, "group_id": group_id, "name": name, "source": source})
        if name in {"pi on taken"}:
            from keyconnect_api.routes.web.keys import _taken

            raise _taken(name)
        return f"sk-kc-secret-{len(out)}", SimpleNamespace(name=name)

    monkeypatch.setattr(device, "issue_key", issue_key)
    return out


async def start(client, name="work-laptop", tool="pi", ip="203.0.113.7"):
    r = await client.post("/api/device/start", json={"client": tool, "device": name}, headers={"x-test-ip": ip})
    assert r.status_code == 200, r.text
    return r.json()


async def poll(client, device_code):
    r = await client.post("/api/device/poll", json={"device_code": device_code})
    assert r.status_code == 200, r.text
    return r.json()


async def signed_in(ws, client, keycloak, db, user="u-ana", group="g-platform"):
    await ws.add_user(db, user, group=group)
    sid = await ws.sign_in(client, keycloak, user)
    me = (await client.get("/api/web/me", headers=ws.web(sid))).json()
    return ws.web(sid, me["csrf_token"])


@pytest.fixture(autouse=True)
def client_ip(monkeypatch):
    """The ASGI test client has no real peer address: take it from a test header."""
    from keyconnect_api.security import ratelimit

    monkeypatch.setattr(device, "client_ip", lambda request: request.headers.get("x-test-ip", "198.51.100.1"))
    ratelimit.reset_trust()


async def test_start_returns_a_short_lived_user_code_and_the_verification_address(client, db):
    s = await start(client)
    assert USER_CODE.match(s["user_code"]) and len(s["device_code"]) >= 40
    assert s["verification_uri"] == "https://kc.test/device" and s["expires_in"] == 600 and s["interval"] == 5
    async with db() as x:
        row = (await x.execute(select(models.DeviceGrant))).scalar_one()
    stored = " ".join(str(v) for v in vars(row).values())
    assert (
        s["device_code"] not in stored
        and s["user_code"] not in stored
        and s["user_code"].replace("-", "") not in stored
    )
    assert (row.client, row.device_name, row.ip, row.status) == ("pi", "work-laptop", "203.0.113.7", "pending")


async def test_poll_is_pending_until_answered_and_unknown_codes_look_expired(client):
    s = await start(client)
    assert await poll(client, s["device_code"]) == {"status": "pending"}
    assert await poll(client, "not-a-device-code") == {"status": "expired"}


async def test_lookup_shows_tool_device_start_time_and_address(ws, client, keycloak, db):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    r = await client.post(
        "/api/web/device/lookup", json={"user_code": s["user_code"].lower().replace("-", " ")}, headers=h
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["client"], body["device"], body["ip"]) == ("pi", "work-laptop", "203.0.113.7")
    assert body["name"] == "pi on work-laptop" and body["started_at"]


async def test_approve_then_poll_returns_the_key_once(ws, client, keycloak, db, issued):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    r = await client.post("/api/web/device/approve", json={"user_code": s["user_code"]}, headers=h)
    assert r.status_code == 204, r.text
    first = await poll(client, s["device_code"])
    assert first == {
        "status": "approved",
        "api_key": "sk-kc-secret-1",
        "name": "pi on work-laptop",
        "server": "https://kc.test",
    }
    assert issued == [{"user_id": "u-ana", "group_id": "g-platform", "name": "pi on work-laptop", "source": "device"}]
    assert await poll(client, s["device_code"]) == {"status": "expired"}  # single use
    assert len(issued) == 1
    async with db() as x:
        rows = await x.execute(select(models.AuditEvent).where(models.AuditEvent.action == "device.approve"))
        row = rows.scalar_one()
    assert (row.actor, row.source, row.after) == ("u-ana", "web", {"name": "pi on work-laptop"})


async def test_a_used_or_answered_code_cannot_be_approved_again(ws, client, keycloak, db, issued):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    assert (
        await client.post("/api/web/device/approve", json={"user_code": s["user_code"]}, headers=h)
    ).status_code == 204
    for path in ("/api/web/device/approve", "/api/web/device/deny", "/api/web/device/lookup"):
        r = await client.post(path, json={"user_code": s["user_code"]}, headers=h)
        assert r.status_code == 404 and r.json()["error"]["message"] == device.NOT_FOUND, path


async def test_deny_ends_the_sign_in_without_a_key(ws, client, keycloak, db, issued):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    assert (await client.post("/api/web/device/deny", json={"user_code": s["user_code"]}, headers=h)).status_code == 204
    assert await poll(client, s["device_code"]) == {"status": "denied"}
    assert issued == []


async def test_codes_expire_after_ten_minutes(ws, client, keycloak, db, clock, issued):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    await clock.advance(9 * 60 + 59)
    assert await poll(client, s["device_code"]) == {"status": "pending"}
    await clock.advance(2)
    assert await poll(client, s["device_code"]) == {"status": "expired"}
    r = await client.post("/api/web/device/approve", json={"user_code": s["user_code"]}, headers=h)
    assert r.status_code == 404 and issued == []


async def test_approve_needs_the_csrf_token(ws, client, keycloak, db, issued):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    no_csrf = {"cookie": h["cookie"]}
    for path in ("/api/web/device/approve", "/api/web/device/deny", "/api/web/device/lookup"):
        r = await client.post(path, json={"user_code": s["user_code"]}, headers=no_csrf)
        assert r.status_code == 403, path
    assert await poll(client, s["device_code"]) == {"status": "pending"} and issued == []


async def test_without_a_session_approve_is_401(client, issued):
    s = await start(client)
    r = await client.post("/api/web/device/approve", json={"user_code": s["user_code"]})
    assert r.status_code == 401 and issued == []


async def test_member_without_a_group_cannot_approve(ws, client, keycloak, db, issued):
    h = await signed_in(ws, client, keycloak, db, user="u-new", group=None)
    s = await start(client)
    r = await client.post("/api/web/device/approve", json={"user_code": s["user_code"]}, headers=h)
    assert r.status_code == 403 and r.json()["error"]["type"] == "keyconnect_group_required"
    assert await poll(client, s["device_code"]) == {"status": "pending"} and issued == []


async def test_ten_wrong_codes_a_minute_then_429(ws, client, keycloak, db, clock):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    for _ in range(10):
        r = await client.post("/api/web/device/lookup", json={"user_code": "BBBB-BBBB"}, headers=h)
        assert r.status_code == 404
    r = await client.post("/api/web/device/lookup", json={"user_code": s["user_code"]}, headers=h)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    await clock.advance(61)
    r = await client.post("/api/web/device/lookup", json={"user_code": s["user_code"]}, headers=h)
    assert r.status_code == 200


async def test_start_and_poll_are_rate_limited_per_address(client):
    for _ in range(device.DEVICE_PER_MIN):
        await start(client, ip="192.0.2.9")
    r = await client.post("/api/device/start", json={"client": "pi", "device": "x"}, headers={"x-test-ip": "192.0.2.9"})
    assert r.status_code == 429 and r.headers["retry-after"]
    assert (await client.post("/api/device/start", json={"client": "pi", "device": "x"})).status_code == 200


async def test_taken_name_gets_a_number(ws, client, keycloak, db, issued):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client, name="taken")
    await client.post("/api/web/device/approve", json={"user_code": s["user_code"]}, headers=h)
    out = await poll(client, s["device_code"])
    assert out["status"] == "approved" and out["name"] == "pi on taken (2)"


async def test_suspended_after_approval_gets_no_key(ws, client, keycloak, db, issued):
    h = await signed_in(ws, client, keycloak, db)
    s = await start(client)
    await client.post("/api/web/device/approve", json={"user_code": s["user_code"]}, headers=h)
    async with db() as x:
        (await x.get(models.User, "u-ana")).status = "suspended"
        await x.commit()
    assert await poll(client, s["device_code"]) == {"status": "denied"} and issued == []


@pytest.mark.parametrize(
    "body",
    [
        {"client": "", "device": "x"},
        {"client": "pi", "device": ""},
        {"client": "pi", "device": "x" * 65},
        {"client": "p\ni", "device": "x"},
        {"client": "pi", "device": "x", "extra": 1},
    ],
)
async def test_start_refuses_bad_names(client, body):
    assert (await client.post("/api/device/start", json=body)).status_code == 422
