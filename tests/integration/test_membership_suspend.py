"""L2: suspension (keyconnect-owns-membership 2.3, membership "Suspension", D5) on the slot stack.

A realm admin suspends Bob: within 60 s his key gets 401 on both LiteLLM replicas, his desktop app is signed out
(Keycloak offline session deleted through kc-sessions, device revoked) and his web session ends; signing in again
shows "Your access is suspended". Restoring unblocks the key.
"""

import httpx
import kcmembership as members
from kcstack import PROXY, wait_until
from test_sync_events import admin_client, full_sync, new_group, new_user
from test_sync_keys import models_status, route
from test_web_session import signed_in
from test_websec_bff import desktop_token


def test_suspended_member_loses_keys_desktop_and_web_then_restored(stack):
    kc = admin_client(stack)
    gid = new_group(kc, "susp")
    full_sync()
    boss = new_user(kc, "boss")
    members.grant(boss)
    bob = new_user(kc, "bob")
    password = "Bob-pass-1234567"
    kc.put(f"/users/{bob}/reset-password", json={"type": "password", "value": password, "temporary": False})
    members.home(bob, gid)
    secret = route("create", bob, "laptop")["body"]["secret"]
    assert models_status(secret, "a") == 200 and models_status(secret, "b") == 200
    user = {"id": bob, "username": kc.get(f"/users/{bob}").json()["username"], "password": password}
    web = signed_in(user)
    assert web.get("/api/web/me").status_code == 200
    app = {"Authorization": f"Bearer {desktop_token(user)}", "X-KeyConnect-App": "1.0.0"}
    reg = httpx.put(f"{PROXY}/api/app/device", headers=app, json={"label": "bob-laptop", "app_version": "1.0.0"})
    assert reg.status_code == 200, reg.text
    assert kc.get(f"/users/{bob}/offline-sessions/{_client_id(kc, 'kc-desktop')}").json()

    out = members.suspend(bob)
    assert out["status"] == "suspended"
    assert wait_until(lambda: models_status(secret, "a") == 401, timeout=60)
    assert wait_until(lambda: models_status(secret, "b") == 401, timeout=60)
    assert web.get("/api/web/me").status_code == 401  # the KeyConnect web session ended
    assert kc.get(f"/users/{bob}/offline-sessions/{_client_id(kc, 'kc-desktop')}").json() == []
    assert httpx.get(f"{PROXY}/api/app/me", headers=app).status_code == 401  # device revoked: refused at once
    r = signed_in(user).get("/api/web/me")
    assert r.status_code == 403 and r.json()["error"]["message"] == "Your access is suspended"

    members.restore(bob)
    assert wait_until(lambda: models_status(secret, "a") == 200, timeout=60)
    assert wait_until(lambda: models_status(secret, "b") == 200, timeout=60)


def _client_id(kc, client_id: str) -> str:
    return kc.get("/clients", params={"clientId": client_id}).json()[0]["id"]
