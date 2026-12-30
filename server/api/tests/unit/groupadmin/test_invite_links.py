"""L1: invite links (group-administration "Group admin creates invite links" ... "Group admin manages invite links",
web-security "Invite link routes", admin-plugin "Invite link maximum"; tasks 8.1, 8.13).

Token: 256 bits, stored only as its SHA-256 hash, never in the audit, logs or error text; every invalid link state
answers the same 404; the use check is one atomic statement in the membership transaction (two accepts on the last
slot: one joins); the link URL always starts with the configured web base URL."""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime, timedelta

import pytest
from keyconnect_api.db.models import AuditEvent, InviteLink, Membership
from keyconnect_api.groupadmin import links
from keyconnect_api.security import logscrub
from keyconnect_plugin.clock import OFFSET_KEY
from sqlalchemy import select

INVALID = "This invite link is invalid or has expired"


async def _create(client, ga, user="kenji", **body):
    body.setdefault("lifetime", "7d")
    body.setdefault("max_uses", 10)
    return await client.post("/api/web/invite-links", json=body, headers=ga.as_user(user))


def _token(url: str) -> str:
    return url.rsplit("/", 1)[1]


async def test_link_created_shown_once_and_listed(client, ga, db):
    """ "Link created": the URL once; the list shows "0 of 10", expiry, creator; the table holds only the hash."""
    r = await _create(client, ga)
    assert r.status_code == 201, r.text
    url = r.json()["url"]
    assert url.startswith(f"{ga.ORIGIN}/join/") and len(_token(url)) >= 43
    listed = (await client.get("/api/web/invite-links", headers=ga.as_user("kenji"))).json()
    assert listed["group"]["name"] == "design" and listed["lifetimes"] == ["1h", "1d", "7d"]
    row = listed["links"][0]
    assert (row["uses"], row["max_uses"], row["status"]) == (0, 10, "live")
    assert row["made_by"] == {"user_id": "kenji", "name": "Kenji Sato", "former": False}
    assert _token(url) not in str(listed)
    async with db() as s:
        link = (await s.execute(select(InviteLink))).scalar_one()
        audits = list((await s.execute(select(AuditEvent))).scalars())
    assert link.token_hash == hashlib.sha256(_token(url).encode()).hexdigest()  # "Token not stored"
    assert all(_token(url) not in str(a.after) + str(a.object_id) for a in audits)
    assert any(a.action == "invite_link.create" and a.object_id == str(link.id) for a in audits)


async def test_forged_host_keeps_the_web_base_url(client, ga):
    r = await client.post(
        "/api/web/invite-links",
        json={"lifetime": "1d", "max_uses": 1},
        headers={**ga.as_user("kenji"), "Host": "evil.example", "X-Forwarded-Host": "evil.example"},
    )
    assert r.json()["url"].startswith(f"{ga.ORIGIN}/join/")


async def test_lifetime_above_the_realm_maximum_is_422(client, ga, db):
    r = await _create(client, ga, lifetime="30d")
    assert r.status_code == 422
    async with db() as s:
        assert (await s.execute(select(InviteLink))).first() is None


async def test_role_cannot_be_smuggled(client, ga, db):
    r = await _create(client, ga, role="group-admin")
    assert r.status_code == 422
    async with db() as s:
        assert (await s.execute(select(InviteLink))).first() is None


@pytest.mark.parametrize("op", ["create", "list", "revoke"])
async def test_link_for_another_group_is_403(client, ga, db, op):
    """ "Link for another group" (IDOR): Ana of platform names design: 403, refused in the audit, nothing changes."""
    made = await _create(client, ga)
    link_id = made.json()["link"]["id"]
    h = ga.as_user("ana")
    if op == "create":
        r = await client.post("/api/web/invite-links", json={"lifetime": "1d", "group_id": "g-design"}, headers=h)
    elif op == "list":
        r = await client.get("/api/web/invite-links", params={"group_id": "g-design"}, headers=h)
    else:
        r = await client.delete(f"/api/web/invite-links/{link_id}", headers=h)
    assert r.status_code == 403
    async with db() as s:
        rows = list((await s.execute(select(InviteLink))).scalars())
        refused = [a for a in (await s.execute(select(AuditEvent))).scalars() if (a.after or {}).get("outcome")]
    assert len(rows) == 1 and rows[0].revoked_at is None
    assert refused[-1].actor == "ana" and refused[-1].group_id == "g-design"


async def test_member_cannot_make_links(client, ga):
    assert (await _create(client, ga, user="priya")).status_code == 403


async def test_realm_admin_any_group(client, ga):
    r = await _create(client, ga, user="boss", group_id="g-data", lifetime="1h", max_uses=None)
    assert r.status_code == 201
    listed = await client.get("/api/web/invite-links", params={"group_id": "g-data"}, headers=ga.as_user("boss"))
    assert listed.json()["links"][0]["max_uses"] is None


async def test_at_most_twenty_live_links(client, ga):
    for _ in range(20):
        assert (await _create(client, ga, user="boss", group_id="g-design")).status_code == 201
    r = await _create(client, ga, user="boss", group_id="g-design")
    assert r.status_code == 409


async def test_invite_link_maximum(client, ga, db):
    """8.13: realm admins only; 1/7/14/30; audited; lowering cuts new links and leaves live links unchanged."""
    live = (await _create(client, ga)).json()["link"]
    assert (
        await client.put("/api/web/invite-links/settings", json={"days": 30}, headers=ga.as_user("kenji"))
    ).status_code == 403
    assert (
        await client.put("/api/web/invite-links/settings", json={"days": 3}, headers=ga.as_user("boss"))
    ).status_code == 422
    r = await client.put("/api/web/invite-links/settings", json={"days": 30}, headers=ga.as_user("boss"))
    assert r.json() == {"max_days": 30, "lifetimes": ["1h", "1d", "7d", "14d", "30d"]}
    assert (await _create(client, ga, lifetime="30d")).status_code == 201
    r = await client.put("/api/web/invite-links/settings", json={"days": 1}, headers=ga.as_user("boss"))
    assert r.json()["lifetimes"] == ["1h", "1d"]
    assert (await _create(client, ga, lifetime="7d")).status_code == 422
    listed = (await client.get("/api/web/invite-links", headers=ga.as_user("kenji"))).json()
    assert listed["lifetimes"] == ["1h", "1d"]
    assert next(x for x in listed["links"] if x["id"] == live["id"])["expires_at"] == live["expires_at"]
    group = (await client.get("/api/web/group", headers=ga.as_user("kenji"))).json()
    assert group["invite_link_lifetimes"] == ["1h", "1d"]
    async with db() as s:
        rows = [a for a in (await s.execute(select(AuditEvent))).scalars() if a.action == "invite_links.max_days"]
    assert [(r.before, r.after) for r in rows] == [({"days": 7}, {"days": 30}), ({"days": 30}, {"days": 1})]


# ------------------------------------------------------------------ join side


async def test_anonymous_lookup_and_generic_404(client, ga, db, redis):
    url = (await _create(client, ga, max_uses=1)).json()["url"]
    token = _token(url)
    r = await client.get(f"/api/web/invite-links/{token}")
    assert r.status_code == 200
    assert r.json() == {
        "group": "design",
        "inviter": "Kenji Sato",
        "signed_in": False,
        "already_member": None,
        "has_home": None,
    }
    bodies = [(await client.get("/api/web/invite-links/" + "x" * 43)).json()]
    async with db() as s:
        link = (await s.execute(select(InviteLink))).scalar_one()
        link.uses = 1  # used up
        await s.commit()
    bodies.append((await client.get(f"/api/web/invite-links/{token}")).json())
    async with db() as s:
        link = (await s.execute(select(InviteLink))).scalar_one()
        link.uses, link.revoked_at = 0, datetime.now(UTC)
        await s.commit()
    bodies.append((await client.get(f"/api/web/invite-links/{token}")).json())
    async with db() as s:
        link = (await s.execute(select(InviteLink))).scalar_one()
        link.revoked_at, link.expires_at = None, datetime.now(UTC) - timedelta(seconds=1)
        await s.commit()
    bodies.append((await client.get(f"/api/web/invite-links/{token}")).json())
    assert all(b["error"]["message"] == INVALID and b["error"]["code"] == 404 for b in bodies)
    assert len({str(b) for b in bodies}) == 1


async def test_existing_user_from_another_group_joins_ask_only(client, ga, db):
    """ "Existing user from another group" + "Signed-in user joins"."""
    token = _token((await _create(client, ga)).json()["url"])
    info = (await client.get(f"/api/web/invite-links/{token}", headers=ga.as_user("ana"))).json()
    assert info["signed_in"] is True and info["already_member"] is False
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("ana"))
    assert r.json() == {"group": {"id": "g-design", "name": "design"}, "membership": "ask_only"}
    async with db() as s:
        assert (await s.get(Membership, ("ana", "g-platform"))).kind == "home"
        link = (await s.execute(select(InviteLink))).scalar_one()
        join = [a for a in (await s.execute(select(AuditEvent))).scalars() if a.action == "membership.join"][-1]
    assert link.uses == 1 and join.after["invite_link"] == str(link.id) and token not in str(join.after)
    rows = (await client.get("/api/web/group/audit", headers=ga.as_user("kenji"))).json()
    joined = next(r for r in rows if r["action"] == "Joined through invite link")
    assert joined["link"]["made_by"] == "Kenji Sato" and joined["subject"] == "Ana Kovacs"


async def test_user_without_a_group_joins_as_home(client, ga, db):
    token = _token((await _create(client, ga)).json()["url"])
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("lone"))
    assert r.json()["membership"] == "home"


async def test_already_a_member_uses_no_slot(client, ga, db):
    token = _token((await _create(client, ga)).json()["url"])
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("priya"))
    assert r.status_code == 409 and r.json()["error"]["message"] == "You are already in design"
    async with db() as s:
        assert (await s.execute(select(InviteLink))).scalar_one().uses == 0


async def test_revoked_link_stops_at_once(client, ga, db):
    made = (await _create(client, ga)).json()
    assert (
        await client.delete(f"/api/web/invite-links/{made['link']['id']}", headers=ga.as_user("kenji"))
    ).status_code == 204
    r = await client.post(f"/api/web/invite-links/{_token(made['url'])}/accept", headers=ga.as_user("ana"))
    assert r.status_code == 404 and r.json()["error"]["message"] == INVALID
    async with db() as s:
        assert await s.get(Membership, ("ana", "g-design")) is None
        rev = [a for a in (await s.execute(select(AuditEvent))).scalars() if a.action == "invite_link.revoke"]
    assert rev[0].actor == "kenji"  # "Leaked link revoked"


async def test_last_slot_taken_twice(client, ga, db):
    """ "Last slot taken twice": exactly one joins, the other gets the generic answer."""
    token = _token((await _create(client, ga, max_uses=1)).json()["url"])
    a, b = await asyncio.gather(
        client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("ana")),
        client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("lone")),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 404]
    loser = a if a.status_code == 404 else b
    assert loser.json()["error"]["message"] == INVALID
    async with db() as s:
        assert (await s.execute(select(InviteLink))).scalar_one().uses == 1
        joined = (await s.execute(select(Membership).where(Membership.group_id == "g-design"))).scalars().all()
    assert len(joined) == 3  # kenji, priya + one


async def test_accept_without_csrf_token_is_403(client, ga, db):
    token = _token((await _create(client, ga)).json()["url"])
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("ana", csrf=False))
    assert r.status_code == 403
    async with db() as s:
        assert await s.get(Membership, ("ana", "g-design")) is None


async def test_one_person_link_names_who_used_it(client, ga, db):
    """ "Invite person": one use; the list then names who joined; a second person gets the generic answer. A team
    link names nobody."""
    token = _token((await _create(client, ga, max_uses=1)).json()["url"])
    info = (await client.get(f"/api/web/invite-links/{token}", headers=ga.as_user("lone"))).json()
    assert info["has_home"] is False  # new here: the join page joins without a second question
    assert (await client.get(f"/api/web/invite-links/{token}", headers=ga.as_user("ben"))).json()["has_home"] is True
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("lone"))
    assert r.json() == {"group": {"id": "g-design", "name": "design"}, "membership": "home"}
    row = (await client.get("/api/web/invite-links", headers=ga.as_user("kenji"))).json()["links"][0]
    assert (row["status"], row["used_by"]) == ("used_up", "Lone Wolf")
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("ben"))
    assert r.status_code == 404 and r.json()["error"]["message"] == INVALID
    team = _token((await _create(client, ga)).json()["url"])
    await client.post(f"/api/web/invite-links/{team}/accept", headers=ga.as_user("ben"))
    row = (await client.get("/api/web/invite-links", headers=ga.as_user("kenji"))).json()["links"][0]
    assert (row["uses"], row["used_by"]) == (1, None)


async def test_opening_a_link_does_not_use_it(client, ga, db):
    """Chat apps open links for their previews: only joining counts."""
    token = _token((await _create(client, ga, max_uses=1)).json()["url"])
    for _ in range(3):
        assert (await client.get(f"/api/web/invite-links/{token}")).status_code == 200
    async with db() as s:
        assert (await s.execute(select(InviteLink))).scalar_one().uses == 0


async def test_signed_out_hold_then_join_without_a_return_url(client, ga, db):
    """ "Link opened while signed out": the hash is held server side; the sign-in returns to the fixed /join."""
    token = _token((await _create(client, ga)).json()["url"])
    r = await client.post(f"/api/web/invite-links/{token}/hold")
    assert r.json() == {"login": "/api/web/auth/login?return_to=/join",
                        "signup": "/api/web/auth/login?return_to=/join&create=1"}  # fmt: skip
    cookie = r.cookies.get("__Host-kc-join")
    assert cookie and token not in cookie
    h = {**ga.as_user("ana"), "cookie": ga.as_user("ana")["cookie"] + f"; __Host-kc-join={cookie}"}
    info = (await client.get("/api/web/invite-links/held", headers=h)).json()
    assert info["group"] == "design" and info["signed_in"] is True
    r = await client.post("/api/web/invite-links/held/accept", headers=h)
    assert r.json()["membership"] == "ask_only"
    assert (await client.get("/api/web/invite-links/held", headers=h)).status_code == 404


async def test_token_guessing_is_rate_limited_per_ip(client):
    for _ in range(30):
        assert (await client.get("/api/web/invite-links/" + "y" * 43)).status_code == 404
    r = await client.get("/api/web/invite-links/" + "z" * 43)
    assert r.status_code == 429 and r.headers["retry-after"]


def test_token_not_logged():
    """ "Token not logged": the join paths keep the prefix and the link id, never the token."""
    token = "q8Zt3VnR0mKa7xYc2LwP5eJh9sGd1BfU4oNiTyE6Hk"
    line = f'"GET /join/{token} HTTP/1.1" 200 / "POST /api/web/invite-links/{token}/accept HTTP/1.1"'
    out = logscrub.scrub(line)
    assert token not in out and "/join/[redacted]" in out and "/api/web/invite-links/[redacted]/accept" in out
    lid = "0b8c7f2e-1d3a-4c5b-9e6f-7a8b9c0d1e2f"
    assert logscrub.scrub(f"DELETE /api/web/invite-links/{lid}") == f"DELETE /api/web/invite-links/{lid}"
    rec = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s"', ("1.2.3.4", "GET", f"/join/{token}"), None
    )
    logscrub.scrub_record(rec)
    assert token not in rec.getMessage()


async def test_expired_links_deleted_thirty_days_after_expiry(client, ga, db, redis):
    await _create(client, ga, lifetime="1d")
    now = datetime.now(UTC)
    async with db() as s:
        assert await links.cleanup(s, now + timedelta(days=30)) == 0
        assert await links.cleanup(s, now + timedelta(days=31, hours=1)) == 1
        await s.commit()
    await redis.set(OFFSET_KEY, 0)


async def test_creating_a_link_deletes_links_thirty_days_past_expiry(client, ga, db):
    await _create(client, ga, lifetime="1h")
    async with db() as s:
        old = (await s.execute(select(InviteLink))).scalar_one()
        old.expires_at = datetime.now(UTC) - timedelta(days=31)
        await s.commit()
    await _create(client, ga, lifetime="1h")
    async with db() as s:
        assert len((await s.execute(select(InviteLink))).all()) == 1
