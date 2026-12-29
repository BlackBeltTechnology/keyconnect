"""L2 (change group-admins-and-admin-plugin, tasks 4.3 and 8.1, stream F): invite links through
the real stack (Caddy, Keycloak sign-in, both keyconnect-api replicas, Postgres).

- 4.3 "Home group set before joining": a link keeps the home group of someone who has one; their routes answer.
- 4.3 "User in no group": the link makes the inviting group the home group; it works once and names who used it.
- 8.1 race over two replicas: two people accept the last slot of a one-use link at once, one on each keyconnect-api
  replica; exactly one joins.
"""

import concurrent.futures
import os
import uuid

import httpx
import kcmembership as members
import pytest
from test_websec_bff import Browser, admin  # noqa: F401  (fixture)

API = {
    "a": f"http://127.0.0.1:{os.environ.get('KC_PORT_API', '18000')}",
    "b": f"http://127.0.0.1:{os.environ.get('KC_PORT_API_B', '18001')}",
}


def _person(admin, gid: str | None, first: str) -> dict:  # noqa: F811
    """A Keycloak account (to sign in) and its KeyConnect record; `gid` = home group (None: no group)."""
    name, password = f"ga-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    email = f"{name}@example.com"
    r = admin.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": email,
            "emailVerified": True,
            "firstName": first,
            "lastName": "Northwind",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    members.known(uid)
    if gid:
        members.join(uid, gid)
    b = Browser()
    b.sign_in(name, password)
    return {"uid": uid, "email": email, "browser": b, "username": name, "password": password}


def _write(p: dict, method: str, path: str, base: str | None = None, **kw) -> httpx.Response:
    b = p["browser"]
    url = (base or "") + path
    return b.request(method, url, headers={"X-CSRF-Token": b.csrf()}, **kw)


@pytest.fixture(scope="module")
def groups(admin):  # noqa: F811
    tag = uuid.uuid4().hex[:6]
    return {"platform": members.group(f"platform-{tag}"), "design": members.group(f"design-{tag}")}


@pytest.fixture(scope="module")
def ana(admin, groups):  # noqa: F811
    p = _person(admin, groups["design"], "Ana")
    members.grant(p["uid"], members.GROUP_ADMIN)  # group admin of her home group, design
    return p


def _one_person_link(ana) -> str:
    r = _write(ana, "POST", "/api/web/invite-links", json={"lifetime": "7d", "max_uses": 1})
    assert r.status_code == 201, r.text
    return r.json()["url"].rsplit("/", 1)[1]


def test_home_group_set_before_joining(admin, groups, ana):  # noqa: F811
    ben = _person(admin, groups["platform"], "Ben")
    j = _write(ben, "POST", f"/api/web/invite-links/{_one_person_link(ana)}/accept")
    assert j.status_code == 200 and j.json()["membership"] == "ask_only", j.text
    rec = members.show(ben["uid"])
    assert rec["home_group"] == groups["platform"] and groups["design"] in rec["ask_groups"]
    for path in ("/api/web/me", "/api/web/accounts", "/api/web/keys"):
        assert ben["browser"].get(path).status_code == 200, path  # his routes never answer 403


def test_user_in_no_group(admin, groups, ana):  # noqa: F811
    """ "Invite person": the link makes the group the home group of someone new, once, and the list names them."""
    lone = _person(admin, None, "Lea")
    assert members.show(lone["uid"]).get("home_group") is None
    token = _one_person_link(ana)
    assert lone["browser"].get(f"/api/web/invite-links/{token}").json()["has_home"] is False
    j = _write(lone, "POST", f"/api/web/invite-links/{token}/accept")
    assert j.status_code == 200, j.text
    assert members.show(lone["uid"])["home_group"] == groups["design"]
    row = ana["browser"].get("/api/web/invite-links").json()["links"][0]
    assert row["status"] == "used_up" and row["used_by"].startswith("Lea")
    late = _person(admin, None, "Mallory")
    assert _write(late, "POST", f"/api/web/invite-links/{token}/accept").status_code == 404


def test_last_slot_race_over_two_replicas(admin, groups, ana):  # noqa: F811
    r = _write(ana, "POST", "/api/web/invite-links", json={"lifetime": "1d", "max_uses": 1})
    assert r.status_code == 201, r.text
    token = r.json()["url"].rsplit("/", 1)[1]
    a, b = _person(admin, None, "Ines"), _person(admin, None, "Omar")
    csrf = {p["uid"]: p["browser"].csrf() for p in (a, b)}

    def accept(p: dict, base: str) -> int:
        br = p["browser"]
        return br.request(
            "POST", f"{base}/api/web/invite-links/{token}/accept", headers={"X-CSRF-Token": csrf[p["uid"]]}
        ).status_code

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda x: accept(*x), [(a, API["a"]), (b, API["b"])]))
    assert codes[0] == 200 and codes[1] == 404, codes  # one joins; the other gets the generic 404
    homes = [members.show(p["uid"]).get("home_group") for p in (a, b)]
    assert sorted(h or "" for h in homes) == ["", groups["design"]]
