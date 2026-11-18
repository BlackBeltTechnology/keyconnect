"""L2: only admins are LiteLLM internal users, at most 5 by grant time (identity). WP-sync, tasks 5.32, 5.33.

Admins sign in through the gate on `gateway.` and then LiteLLM's own SSO (WP-websec's helpers in
`test_websec_litellm_sso`). Each test clears every `keyconnect-admin` first (the 5-seat cap is slot-wide).
"""

from urllib.parse import urlsplit

import httpx
import pytest
from kcstack import wait_until
from test_sync_admin import _admin_role, _clear_admins, _litellm_user, rkc  # noqa: F401 (fixture)
from test_sync_events import admin_client, full_sync
from test_websec_litellm_sso import GW, drop_default_user, gate_signed_in, litellm_sso, litellm_users


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


def admins(kc, rkc, stack, n: int) -> list:  # noqa: F811
    drop_default_user(stack)
    _clear_admins(kc)
    full_sync()
    out = []
    for _ in range(n):
        b, uid = gate_signed_in(kc, clear=False)
        assert wait_until(lambda u=uid: rkc.hget(f"kc:user:{u}", "is_admin") == "1", timeout=10)
        out.append((b, uid))
    return out


def admitted(b) -> bool:
    r = litellm_sso(b)
    return "token" in b.jar and urlsplit(r.headers.get("location", "")).path.startswith("/ui")


def test_fifth_admin_gets_a_seat_and_the_admin_site(kc, rkc, stack, litellm_admin):  # noqa: F811
    """E317 (5.32): 4 admins seated; a 5th granted + sync -> 5 LiteLLM users, the 5th `proxy_admin`; the gate
    lets the 5th open `gateway.`."""
    four = admins(kc, rkc, stack, 4)
    assert litellm_users(litellm_admin) == 4
    b5, uid5 = admins_more(kc, rkc)
    full_sync()
    assert litellm_users(litellm_admin) == 5
    assert _litellm_user(litellm_admin, uid5)["user_role"] == "proxy_admin"
    assert all(_litellm_user(litellm_admin, uid) for _b, uid in four)
    assert admitted(b5)


def admins_more(kc, rkc):  # noqa: F811
    b, uid = gate_signed_in(kc, clear=False)
    assert wait_until(lambda: rkc.hget(f"kc:user:{uid}", "is_admin") == "1", timeout=10)
    return b, uid


def test_role_removed_from_second_seats_the_sixth(kc, rkc, stack, litellm_admin):  # noqa: F811
    """E318 (5.33): 6 admins by grant time, the 6th refused; #2 loses the role + sync -> LiteLLM users
    #1,#3,#4,#5,#6; #6 opens `gateway.` without "seats are full"."""
    six = admins(kc, rkc, stack, 6)
    b6 = six[5][0]
    r = b6.go("GET", f"{GW}/sso/key/generate")
    assert r.status_code == 403 and "seats are full" in r.text
    uid2 = six[1][1]
    kc.request("DELETE", f"/users/{uid2}/role-mappings/realm", json=[_admin_role(kc)]).raise_for_status()
    assert wait_until(lambda: rkc.hget(f"kc:user:{uid2}", "is_admin") == "0", timeout=10)
    full_sync()
    want = {six[i][1] for i in (0, 2, 3, 4, 5)}
    assert wait_until(lambda: {u for u in want if _litellm_user(litellm_admin, u)} == want, timeout=30)
    assert _litellm_user(litellm_admin, uid2) is None and litellm_users(litellm_admin) == 5
    r = b6.go("GET", f"{GW}/ui/")
    assert "seats are full" not in r.text
    assert admitted(b6)
