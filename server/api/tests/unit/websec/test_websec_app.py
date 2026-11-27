"""Desktop bearer check, `X-KeyConnect-App` 426, `/api/app/me`, device registration (L1).

Scenarios from tasks 10.9, 10.32, 10.51, 10.69 and the desktop route class.
"""

import time

import pytest
from keyconnect_api.security import appversion


def bearer(token: str, version: str | None = "1.0.0") -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if version is not None:
        h[appversion.HEADER] = version
    return h


@pytest.mark.parametrize(
    "version,minimum,must_update",
    [
        ("0.9.9", "1.0.0", True),
        ("1.0.0", "1.0.0", False),
        ("1.0.1", "1.0.0", False),
        (None, "1.0.0", True),
        ("", "1.0.0", True),
        ("abc", "1.0.0", True),
        ("1.0", "1.0.0", True),
        ("1.0.0-rc.1", "1.0.0", True),
        ("1.0.1-rc.1", "1.0.0", False),
        ("1.0.0-alpha", "1.0.0-alpha.1", True),
        ("1.0.0-alpha.1", "1.0.0-alpha.beta", True),
        ("1.0.0-beta.2", "1.0.0-beta.11", True),
        ("1.0.0+build.5", "1.0.0", False),
        ("01.0.0", "1.0.0", True),
        ("0.0.0", "0.0.0", False),
    ],
)
def test_semver_order(version, minimum, must_update):
    assert appversion.below(version, minimum) is must_update


async def test_desktop_token_accepted_without_csrf(ws, client, keycloak, db):
    await ws.add_user(db)
    r = await client.get("/api/app/me", headers=bearer(keycloak.access_token("u-ana", "kc-desktop")))
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["user_id"] == "u-ana" and me["group"] == {"id": "g-platform", "name": "platform"}
    assert me["notifications"] == {
        "asks": True,
        "answers": True,
        "login_expiry": True,
        "gift_almost_gone": False,
        "running_low": True,
    }


async def test_wrong_tokens_are_401(ws, client, keycloak, db):
    """E366 (10.9): azp=kc-web, expired 1 s ago, other realm issuer; plus kc-gate, ID token, forged key."""
    from cryptography.hazmat.primitives.asymmetric import rsa

    await ws.add_user(db)
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = time.time()
    tokens = [
        keycloak.access_token("u-ana", "kc-web"),
        keycloak.access_token("u-ana", "kc-gate"),
        keycloak.access_token("u-ana", "kc-desktop", exp=now - 1),
        keycloak.access_token("u-ana", "kc-desktop", iss="https://kc.test/auth/realms/other"),
        keycloak.access_token("u-ana", "kc-desktop", typ="ID"),
        keycloak.sign({"iss": ws.ISSUER, "sub": "u-ana", "azp": "kc-desktop", "exp": now + 300}, key=other_key),
        keycloak.sign({"iss": ws.ISSUER, "sub": "u-ana", "azp": "kc-desktop", "exp": now + 300}, alg="none"),
        "not-a-jwt",
    ]
    for t in tokens:
        r = await client.get("/api/app/accounts", headers=bearer(t))
        assert r.status_code == 401, t
        assert r.json()["error"]["type"] == "keyconnect_unauthenticated"


async def test_session_cookie_on_a_desktop_route_is_401(ws, client, keycloak, db):
    await ws.add_user(db)
    sid = await ws.sign_in(client, keycloak)
    assert (await client.get("/api/app/accounts", headers=ws.web(sid))).status_code == 401


async def test_app_version_gate(ws, client, keycloak, db):
    """E389 (10.32), E3018 (10.51): minAppVersion 1.0.0."""
    await ws.add_user(db)
    token = keycloak.access_token("u-ana", "kc-desktop")
    expect = {"0.9.9": 426, None: 426, "abc": 426, "1.0.0-rc.1": 426, "1.0.0": 200, "1.0.1": 200, "1.0.1-rc.1": 200}
    for version, status in expect.items():
        r = await client.get("/api/app/me", headers=bearer(token, version))
        assert r.status_code == status, (version, r.text)
        if status == 426:
            err = r.json()["error"]
            assert err["type"] == "keyconnect_app_update_required" and err["min_app_version"] == "1.0.0"
            assert err["update_manifest_url"] == "https://kc.test/updates/latest.json"


async def test_old_app_cannot_change_anything(ws, client, keycloak, db):
    """X320 (10.69): app 0.9.0 posting an ask gets 426 (before the handler runs)."""
    await ws.add_user(db)
    r = await client.post(
        "/api/app/asks",
        headers=bearer(keycloak.access_token("u-ana", "kc-desktop"), "0.9.0"),
        json={"account_id": "00000000-0000-0000-0000-000000000001", "amount": 10, "unit": "pct", "duration": "1d"},
    )
    assert r.status_code == 426


async def test_group_and_role_come_from_the_store_not_the_token(ws, client, keycloak, db):
    await ws.add_user(db, group=None)
    token = keycloak.sign(
        {
            "iss": ws.ISSUER,
            "sub": "u-ana",
            "azp": "kc-desktop",
            "typ": "Bearer",
            "exp": time.time() + 300,
            "groups": ["/platform"],
            "realm_access": {"roles": ["keyconnect-admin"]},
        }
    )
    me = (await client.get("/api/app/me", headers=bearer(token))).json()
    assert me["group"] is None and me["group_state"] == "none"


async def test_notifications_and_device_registration(ws, client, keycloak, db):
    from keyconnect_api.db import models
    from sqlalchemy import select

    await ws.add_user(db)
    h = bearer(keycloak.access_token("u-ana", "kc-desktop", sid="off-1"))
    prefs = {"asks": False, "answers": True, "login_expiry": True, "gift_almost_gone": True, "running_low": False}
    assert (await client.put("/api/app/me/notifications", headers=h, json=prefs)).json() == prefs
    assert (await client.get("/api/app/me", headers=h)).json()["notifications"] == prefs
    assert (await client.put("/api/app/me/notifications", headers=h, json={**prefs, "x": 1})).status_code == 422
    first = await client.put("/api/app/device", headers=h, json={"label": "MacBook Pro", "app_version": "1.0.0"})
    again = await client.put("/api/app/device", headers=h, json={"label": "Work Mac", "app_version": "1.0.1"})
    assert first.status_code == 200 and first.json() == again.json()
    async with db() as s:
        dev = (await s.execute(select(models.Device))).scalar_one()
    assert (dev.label, dev.app_version, dev.keycloak_session_id) == ("Work Mac", "1.0.1", "off-1")


async def test_unknown_user_is_synced_then_answered(ws, client, keycloak, db):
    from keyconnect_api.identity import service

    class FakeSync:
        async def user(self, user_id):
            await ws.add_user(db, user_id)

    service.set_sync(FakeSync())  # type: ignore[arg-type]
    try:
        r = await client.get("/api/app/me", headers=bearer(keycloak.access_token("u-new", "kc-desktop")))
    finally:
        service.set_sync(None)
    assert r.status_code == 200 and r.json()["user_id"] == "u-new"


async def test_devices_listed_and_revoked_in_keycloak(ws, client, keycloak, db):
    """Users can revoke signed-in devices: the offline session is deleted and the app's token stops at once."""
    await ws.add_user(db)
    await ws.add_user(db, "u-ben")
    mac = bearer(keycloak.access_token("u-ana", "kc-desktop", sid="off-mac"))
    pad = bearer(keycloak.access_token("u-ana", "kc-desktop", sid="off-pad"))
    ben = bearer(keycloak.access_token("u-ben", "kc-desktop", sid="off-ben"))
    for h, label in ((mac, "MacBook Pro"), (pad, "ThinkPad"), (ben, "Ben PC")):
        assert (
            await client.put("/api/app/device", headers=h, json={"label": label, "app_version": "1.0.0"})
        ).status_code == 200
    sid = await ws.sign_in(client, keycloak)
    listed = (await client.get("/api/web/devices", headers=ws.web(sid))).json()
    assert sorted(d["label"] for d in listed) == ["MacBook Pro", "ThinkPad"]
    csrf = (await client.get("/api/web/me", headers=ws.web(sid))).json()["csrf_token"]
    pad_id = next(d["id"] for d in listed if d["label"] == "ThinkPad")
    ben_sid = await ws.sign_in(client, keycloak, "u-ben")
    ben_csrf = (await client.get("/api/web/me", headers=ws.web(ben_sid))).json()["csrf_token"]
    assert (await client.delete(f"/api/web/devices/{pad_id}", headers=ws.web(ben_sid, ben_csrf))).status_code == 404
    assert (await client.delete(f"/api/web/devices/{pad_id}", headers=ws.web(sid, csrf))).status_code == 204
    assert keycloak.deleted_offline == ["off-pad"]
    assert (await client.get("/api/app/me", headers=pad)).status_code == 401
    assert (await client.get("/api/app/me", headers=mac)).status_code == 200
    assert [d["label"] for d in (await client.get("/api/web/devices", headers=ws.web(sid))).json()] == ["MacBook Pro"]
    assert (await client.delete(f"/api/web/devices/{pad_id}", headers=ws.web(sid, csrf))).status_code == 404


async def test_revoke_is_committed_before_the_stream_is_told(ws, client, keycloak, db, rt, monkeypatch):
    """P307 (10.54): the event stream re-checks on the `sessions` message, so the revoke must be visible then."""
    from keyconnect_api.db.models import Device
    from sqlalchemy import select

    await ws.add_user(db)
    pad = bearer(keycloak.access_token("u-ana", "kc-desktop", sid="off-pad"))
    await client.put("/api/app/device", headers=pad, json={"label": "ThinkPad", "app_version": "1.0.0"})
    seen: list[object] = []
    publish = rt.redis.publish

    async def spy(channel, payload):
        async with db() as s:
            seen.append((await s.execute(select(Device.revoked_at))).scalar_one())
        return await publish(channel, payload)

    monkeypatch.setattr(rt.redis, "publish", spy)
    sid = await ws.sign_in(client, keycloak)
    csrf = (await client.get("/api/web/me", headers=ws.web(sid))).json()["csrf_token"]
    dev_id = (await client.get("/api/web/devices", headers=ws.web(sid))).json()[0]["id"]
    assert (await client.delete(f"/api/web/devices/{dev_id}", headers=ws.web(sid, csrf))).status_code == 204
    assert seen and seen[-1] is not None


async def test_app_signout_ends_its_offline_session(ws, client, keycloak, db):
    await ws.add_user(db)
    h = bearer(keycloak.access_token("u-ana", "kc-desktop", sid="off-1"))
    await client.put("/api/app/device", headers=h, json={"label": "Mac", "app_version": "1.0.0"})
    assert (await client.post("/api/app/signout", headers=h)).status_code == 204
    assert keycloak.deleted_offline == ["off-1"]
    assert (await client.get("/api/app/me", headers=h)).status_code == 401


async def test_me_gives_admins_the_litellm_admin_link_and_members_none(ws, client, keycloak, db):
    """web-frontend "Admin link to LiteLLM": admins get the gateway UI (SSO auto-redirect), members nothing."""
    await ws.add_user(db, "u-ana", admin=True)
    await ws.add_user(db, "u-ben", name="Ben")
    admin = (await client.get("/api/web/me", headers=ws.web(await ws.sign_in(client, keycloak, "u-ana")))).json()
    member = (await client.get("/api/web/me", headers=ws.web(await ws.sign_in(client, keycloak, "u-ben")))).json()
    assert admin["litellm_admin_url"] == "https://gateway.kc.test/ui/"
    assert member["litellm_admin_url"] is None
