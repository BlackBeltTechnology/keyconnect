"""L2 device sign-in for tools (group-admins-and-admin-plugin 9.6; pi-provider-package "Device sign-in creates a named
API key") through the stack's edge: a tool starts a sign-in, the person approves it in the web client, the next poll
returns a new API key named "<tool> on <device>" that works on `/v1/models`, listed on the API access page; a second
poll answers "expired"."""

import httpx
from kcstack import PROXY
from test_websec_bff import Browser, admin, group, reset_signin_limit, user  # noqa: F401 (fixtures)


def test_approve_then_poll_returns_a_working_named_key(user):  # noqa: F811
    tool = httpx.Client(base_url=PROXY, timeout=30)
    started = tool.post("/api/device/start", json={"client": "pi", "device": "work-laptop"})
    assert started.status_code == 200, started.text
    s = started.json()
    assert s["verification_uri"] == f"{PROXY}/device" and s["expires_in"] == 600
    assert tool.post("/api/device/poll", json={"device_code": s["device_code"]}).json() == {"status": "pending"}

    reset_signin_limit()
    b = Browser()
    b.sign_in(user["username"], user["password"])
    assert b.get("/device?code=" + s["user_code"]).status_code == 200  # the web client page (the code is not used)
    h = {"X-CSRF-Token": b.csrf()}
    seen = b.post("/api/web/device/lookup", json={"user_code": s["user_code"]}, headers=h)
    assert seen.status_code == 200 and seen.json()["name"] == "pi on work-laptop", seen.text
    assert b.post("/api/web/device/approve", json={"user_code": s["user_code"]}).status_code == 403  # no CSRF token
    approved = b.post("/api/web/device/approve", json={"user_code": s["user_code"]}, headers=h)
    assert approved.status_code == 204, approved.text

    got = tool.post("/api/device/poll", json={"device_code": s["device_code"]}).json()
    assert got["status"] == "approved" and got["name"] == "pi on work-laptop" and got["server"] == PROXY
    assert got["api_key"].startswith("sk-")
    assert tool.post("/api/device/poll", json={"device_code": s["device_code"]}).json() == {"status": "expired"}
    models = tool.get("/v1/models", headers={"Authorization": f"Bearer {got['api_key']}"})
    assert models.status_code == 200, models.text
    listed = b.get("/api/web/keys").json()
    assert [k["name"] for k in listed if k["name"] == "pi on work-laptop"] == ["pi on work-laptop"]


def test_denied_sign_in_gets_no_key(user):  # noqa: F811
    tool = httpx.Client(base_url=PROXY, timeout=30)
    s = tool.post("/api/device/start", json={"client": "pi", "device": "other"}).json()
    reset_signin_limit()
    b = Browser()
    b.sign_in(user["username"], user["password"])
    r = b.post("/api/web/device/deny", json={"user_code": s["user_code"]}, headers={"X-CSRF-Token": b.csrf()})
    assert r.status_code == 204
    assert tool.post("/api/device/poll", json={"device_code": s["device_code"]}).json() == {"status": "denied"}
    assert not [k for k in b.get("/api/web/keys").json() if k["name"] == "pi on other"]
