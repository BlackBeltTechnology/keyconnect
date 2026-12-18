"""L2 (change group-admins-and-admin-plugin, tasks 4.3 and 8.1, stream F): group-admin invites and invite links through
the real stack (Caddy, Keycloak sign-in, both keyconnect-api replicas, Postgres, mailpit).

- 4.3 "Home group set before joining": an ask-only invite accepted keeps the home group; the person's routes answer.
- 4.3 "User in no group": accepting makes the inviting group the home group.
- 4.3 "Link used with another email": a personal join link opened by someone signed in with another email joins nobody.
- 8.1 race over two replicas: two people accept the last slot of a one-use link at once, one on each keyconnect-api
  replica; exactly one joins.
"""

import concurrent.futures
import os
import re
import uuid

import httpx
import kcmembership as members
import pytest
from test_websec_bff import Browser, admin  # noqa: F401  (fixture)

API = {
    "a": f"http://127.0.0.1:{os.environ.get('KC_PORT_API', '18000')}",
    "b": f"http://127.0.0.1:{os.environ.get('KC_PORT_API_B', '18001')}",
}
MAIL = f"http://127.0.0.1:{os.environ.get('KC_PORT_MAIL', '18025')}"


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


def test_home_group_set_before_joining(admin, groups, ana):  # noqa: F811
    ben = _person(admin, groups["platform"], "Ben")
    r = _write(ana, "POST", "/api/web/group/invites", json={"email": ben["email"]})
    assert r.status_code == 201, r.text
    cards = ben["browser"].get("/api/web/invites").json()
    card = next(c for c in cards if c["group"]["id"] == groups["design"])
    j = _write(ben, "POST", f"/api/web/invites/{card['id']}/accept")
    assert j.status_code == 200 and j.json()["membership"] == "ask_only", j.text
    rec = members.show(ben["uid"])
    assert rec["home_group"] == groups["platform"] and groups["design"] in rec["ask_groups"]
    for path in ("/api/web/me", "/api/web/accounts", "/api/web/keys", "/api/web/invites"):
        assert ben["browser"].get(path).status_code == 200, path  # his routes never answer 403


def test_user_in_no_group(admin, groups, ana):  # noqa: F811
    """A person without a home group is invited by email ("Add person" offers no ask-only invite for them); accepting
    the personal link makes the inviting group their home group."""
    lone = _person(admin, None, "Lea")
    assert members.show(lone["uid"]).get("home_group") is None
    look = _write(ana, "POST", "/api/web/group/lookup", json={"email": lone["email"]})
    assert look.status_code == 200 and look.json()["kind"] == "new", look.text
    r = _write(ana, "POST", "/api/web/group/people", json={"email": lone["email"]})
    assert r.status_code == 201, r.text
    token = (r.json()["join_url"] or _mailed_link(lone["email"])).rsplit("/", 1)[1]
    assert lone["browser"].get(f"/api/web/invite-links/{token}").json()["email_matches"] is True
    j = _write(lone, "POST", f"/api/web/invite-links/{token}/accept")
    assert j.status_code == 200, j.text
    assert members.show(lone["uid"])["home_group"] == groups["design"]


def _mailed_link(to: str) -> str:
    msgs = httpx.get(f"{MAIL}/api/v1/search", params={"query": f"to:{to}"}).json()["messages"]
    assert msgs, f"no mail to {to}"
    body = httpx.get(f"{MAIL}/api/v1/message/{msgs[0]['ID']}").json()["Text"]
    return re.search(r"https?://\S+/join/\S+", body).group(0).rstrip(".")


def test_link_used_with_another_email(admin, groups, ana):  # noqa: F811
    lea_email = f"lea-{uuid.uuid4().hex[:6]}@example.com"
    r = _write(ana, "POST", "/api/web/group/people", json={"email": lea_email})
    assert r.status_code == 201, r.text
    token = (r.json()["join_url"] or _mailed_link(lea_email)).rsplit("/", 1)[1]
    mallory = _person(admin, None, "Mallory")
    info = mallory["browser"].get(f"/api/web/invite-links/{token}").json()
    assert info["kind"] == "personal" and info["email_matches"] is False
    j = _write(mallory, "POST", f"/api/web/invite-links/{token}/accept")
    assert j.status_code in (403, 409) and "another email" in j.json()["error"]["message"], j.text
    assert members.show(mallory["uid"]).get("home_group") is None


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
