"""L2 performance of authorization changes: an admin's KPI scope "all" is refused within 10 s of the
`keyconnect-admin` role being removed in Keycloak (event -> membership store -> next request).

Task 10.53 (P306).
"""

import time
import uuid

import kcmembership as members
import pytest
from kcstack import wait_until
from test_web_session import make_user  # noqa: F401
from test_websec_bff import Browser
from test_websec_keys import fresh_admin

TRIALS, LIMIT_S, WINDOW_S = 10, 10.0, 30.0
ALL = "/api/web/kpi/overview?scope=all&range=24h"


@pytest.fixture
def admin_user(stack, make_user):  # noqa: F811
    kc = fresh_admin(stack)
    gid = members.group(f"perf-{uuid.uuid4().hex[:6]}")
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
    members.join(uid, gid)
    other = make_user()["id"]  # on a fresh stack the removed admin would be the last one, which is refused
    members.grant(other)
    yield {"id": uid, "username": name, "password": password}
    members.drop_admin(other)
    fresh_admin(stack).delete(f"/users/{uid}")


def set_admin(stack, uid: str, on: bool) -> None:
    if on:
        members.grant(uid)
    else:
        members.revoke(uid)  # a refusal ("Appoint another admin first") fails here, not as a slow removal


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
