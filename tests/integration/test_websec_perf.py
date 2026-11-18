"""L2 performance of authorization changes: an admin's KPI scope "all" is refused within 10 s of the
`keyconnect-admin` role being removed in Keycloak (event -> membership store -> next request).

Task 10.53 (P306).
"""

import time
import uuid

import pytest
from kcstack import wait_until
from test_websec_bff import Browser
from test_websec_keys import fresh_admin

TRIALS, LIMIT_S, WINDOW_S = 10, 10.0, 30.0
ALL = "/api/web/kpi/overview?scope=all&range=24h"


@pytest.fixture
def admin_user(stack):
    kc = fresh_admin(stack)
    gid = kc.post("/groups", json={"name": f"perf-{uuid.uuid4().hex[:6]}"}).headers["Location"].rsplit("/", 1)[1]
    name, password = f"perf-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    r = kc.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@test.invalid",
            "emailVerified": True,
            "firstName": "Perf",
            "lastName": "Admin",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    kc.put(f"/users/{uid}/groups/{gid}").raise_for_status()
    yield {"id": uid, "username": name, "password": password}
    fresh_admin(stack).delete(f"/users/{uid}")


def set_admin(stack, uid: str, on: bool) -> None:
    kc = fresh_admin(stack)
    role = kc.get("/roles/keyconnect-admin").json()
    kc.request("POST" if on else "DELETE", f"/users/{uid}/role-mappings/realm", json=[role]).raise_for_status()


def test_role_removal_reaches_kpi_scope_within_10s(stack, admin_user):
    b = Browser()
    b.sign_in(admin_user["username"], admin_user["password"])
    worst = 0.0
    for trial in range(TRIALS):
        set_admin(stack, admin_user["id"], True)
        assert wait_until(lambda: b.get(ALL).status_code == 200, WINDOW_S), f"trial {trial}: role grant not seen"
        set_admin(stack, admin_user["id"], False)
        t0 = time.monotonic()
        status = 200
        while status != 403 and time.monotonic() - t0 < WINDOW_S:
            time.sleep(1)  # the web client polls every 1 s
            status = b.get(ALL).status_code
        took = time.monotonic() - t0
        assert status == 403, f"trial {trial}: still {status} after {took:.1f} s"
        worst = max(worst, took)
    assert worst <= LIMIT_S, worst
