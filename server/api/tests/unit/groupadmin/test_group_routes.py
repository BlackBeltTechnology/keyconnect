"""L1: `/api/web/group/*` (group-administration, identity, web-security; tasks 3.2, 3.3, 4.2, 4.4).

Scope from KeyConnect's records on every call: the group admin's home group only; a member, a user without a home
group, a request naming another group and an ask-only group are refused (403, written to the audit as refused).
Writes are membership-service calls or audited row changes with source "web (group admin)"; rate limits 20 new
users or invites and 60 other writes per hour."""

from datetime import UTC, datetime

import pytest
from keyconnect_api.db.models import AuditEvent, GroupInvite, Membership, Role
from keyconnect_api.errors import NEED_INVITE
from keyconnect_api.identity.membership import Actor
from keyconnect_plugin.clock import OFFSET_KEY
from sqlalchemy import select

ROOT = Actor("boss", "test")
GROUP_GETS = ["/api/web/group", "/api/web/group/members", "/api/web/group/sharing", "/api/web/group/audit",
              "/api/web/group/preview-options"]  # fmt: skip
GROUP_WRITES = [
    ("POST", "/api/web/group/lookup", {"email": "x@example.com"}),
    ("POST", "/api/web/group/people", {"email": "x@example.com"}),
    ("POST", "/api/web/group/invites", {"email": "priya@example.com"}),
    ("PUT", "/api/web/group/settings", {"token": "t", "defaultLimit": 40}),
    ("DELETE", "/api/web/group/members/ben", None),
    ("DELETE", "/api/web/group/invites/00000000-0000-0000-0000-000000000000", None),
    (
        "POST",
        "/api/web/group/preview",
        {"user_id": "ben", "model": "m", "spareOrder": [{"key": "reset", "dir": "asc"}]},
    ),
]


async def _call(client, method, path, body, headers):
    return await client.request(method, path, json=body, headers=headers)


async def _audit(db, action=None):
    async with db() as s:
        q = select(AuditEvent).order_by(AuditEvent.id)
        if action:
            q = q.where(AuditEvent.action == action)
        return list((await s.execute(q)).scalars())


async def _clock(redis, hours: float) -> None:
    await redis.set(OFFSET_KEY, int(hours * 3600 * 1000))


# ------------------------------------------------------------------ scope (3.2, 3.3)


async def test_group_admin_of_platform_sees_my_group(client, ga):
    """Group admin role scoped to the home group: "My group" for platform."""
    me = (await client.get("/api/web/me", headers=ga.as_user("ana"))).json()
    assert me["is_group_admin"] is True and me["group"]["name"] == "platform"
    r = await client.get("/api/web/group", headers=ga.as_user("ana"))
    assert r.status_code == 200 and r.json()["group"]["name"] == "platform"
    assert (await client.get("/api/web/me", headers=ga.as_user("bob"))).json()["is_group_admin"] is False


@pytest.mark.parametrize("path", GROUP_GETS)
async def test_member_refused_on_every_read(client, ga, path):
    r = await client.get(path, headers=ga.as_user("bob"))
    assert r.status_code == 403


@pytest.mark.parametrize(("method", "path", "body"), GROUP_WRITES)
async def test_member_refused_on_every_write(client, ga, db, method, path, body):
    """web-security "Member calls a group-admin route": 403, nothing created, the attempt audited as refused."""
    r = await _call(client, method, path, body, ga.as_user("bob"))
    assert r.status_code == 403
    async with db() as s:
        assert (await s.execute(select(GroupInvite))).first() is None
    refused = [a for a in await _audit(db) if (a.after or {}).get("outcome") == "refused"]
    assert refused and refused[-1].actor == "bob" and refused[-1].source == "web (group admin)"


@pytest.mark.parametrize(("method", "path", "body"), GROUP_WRITES)
async def test_group_admin_naming_another_group_refused(client, ga, db, method, path, body):
    """ "Ask-only group not administered" / "Group admin names another group": 403 and nothing in design changes."""
    async with db() as s:
        s.add(Membership(user_id="ana", group_id="g-design", kind="ask_only"))
        await s.commit()
    if body is None:
        path = f"{path}?group_id=g-design"
    else:
        body = {**body, "group_id": "g-design"}
    r = await _call(client, method, path, body, ga.as_user("ana"))
    assert r.status_code == 403
    refused = [a for a in await _audit(db) if (a.after or {}).get("outcome") == "refused"]
    assert refused[-1].group_id == "g-design"
    async with db() as s:
        assert (await s.execute(select(GroupInvite))).first() is None


@pytest.mark.parametrize("path", GROUP_GETS)
async def test_role_without_a_home_group_refused(client, ga, db, path):
    """ "Role without a home group": every group-admin route answers 403 "You need an invite..."."""
    async with db() as s:
        await s.execute(Role.__table__.delete().where(Role.user_id == "ana"))
        await s.execute(Membership.__table__.delete().where(Membership.user_id == "ana"))
        await s.commit()
    r = await client.get(path, headers=ga.as_user("ana"))
    assert r.status_code == 403 and r.json()["error"]["message"] == NEED_INVITE


async def test_home_group_change_ends_group_admin_rights_in_the_same_request(client, ga, db, svc):
    """identity "Losing the group admin role or home group ends group admin rights": the role is removed and audited
    with the home group change; the next group-admin call is 403; his pending invite can still be accepted."""
    r = await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=ga.as_user("kenji"))
    assert r.status_code == 201
    invite_id = r.json()["invite_id"]
    await svc.set_home(ROOT, "kenji", "g-platform")
    async with db() as s:
        assert await s.get(Role, ("kenji", "keyconnect-group-admin")) is None
    row = (await _audit(db, "membership.home"))[-1]
    assert row.before["role"] == "group admin of design" and row.after["role"] == "member"
    assert (await client.get("/api/web/group/members", headers=ga.as_user("kenji"))).status_code == 403
    listed = (await client.get("/api/web/group/members", headers=ga.as_user("priya"))).status_code
    assert listed == 403
    r = await client.post(f"/api/web/invites/{invite_id}/accept", headers=ga.as_user("ana"))
    assert r.status_code == 200 and r.json() == {
        "group": {"id": "g-design", "name": "design"},
        "membership": "ask_only",
    }


async def test_role_removed_applies_on_the_next_request(client, ga, svc):
    assert (await client.get("/api/web/group", headers=ga.as_user("ana"))).status_code == 200
    await svc.remove_role(ROOT, "ana", "keyconnect-group-admin")
    assert (await client.get("/api/web/group", headers=ga.as_user("ana"))).status_code == 403


# ------------------------------------------------------------------ members and invites (4.2, 4.3)


async def test_members_lists_home_and_ask_only_with_roles(client, ga, db):
    async with db() as s:
        s.add(Membership(user_id="priya", group_id="g-platform", kind="ask_only"))
        await s.commit()
    body = (await client.get("/api/web/group/members", headers=ga.as_user("ana"))).json()
    by = {m["name"]: m for m in body["members"]}
    assert by["Ana Kovacs"]["role"] == "group_admin" and by["Rita Boss"]["role"] == "realm_admin"
    assert by["Priya Nair"]["kind"] == "ask_only" and by["Priya Nair"]["home_group"] == "design"
    assert by["Priya Nair"]["email"] is None and by["Ben Okafor"]["email"] == "ben@example.com"
    assert [m["kind"] for m in body["members"]][-1] == "ask_only"


async def test_new_user_without_email_gets_the_link_once(client, ga, db, rt):
    """ "New user without email": the personal link is shown once; only its hash is stored; it never comes back."""
    r = await client.post(
        "/api/web/group/people",
        json={"email": "Lea@Example.com"},
        headers={**ga.as_user("ana"), "Host": "evil.example"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["emailed"] is False and body["join_url"].startswith(f"{ga.ORIGIN}/join/")
    token = body["join_url"].rsplit("/", 1)[1]
    async with db() as s:
        inv = (await s.execute(select(GroupInvite))).scalar_one()
    assert inv.invitee_email == "lea@example.com" and inv.token_hash and token not in inv.token_hash
    listed = (await client.get("/api/web/group/members", headers=ga.as_user("ana"))).text
    assert token not in listed and "lea@example.com" in listed
    assert all(token not in str(a.after) for a in await _audit(db))


async def test_new_user_with_email_configured_gets_mail(client, ga, rt, monkeypatch):
    """ "New user with email configured": "Ana invited you to platform on KeyConnect"; no link in the answer."""
    from keyconnect_api import mail

    sent = []

    async def fake_send(settings, to, subject, body):
        sent.append((to, subject, body))
        return True

    monkeypatch.setattr(mail, "send", fake_send)
    r = await client.post("/api/web/group/people", json={"email": "lea@example.com"}, headers=ga.as_user("ana"))
    assert r.json()["emailed"] is True and r.json()["join_url"] is None
    assert sent[0][0] == "lea@example.com" and sent[0][1] == "Ana Kovacs invited you to platform on KeyConnect"
    assert f"{ga.ORIGIN}/join/" in sent[0][2]


async def test_email_already_used_offers_an_ask_only_invite(client, ga, db):
    """ "Email already used": no join link; an ask-only invite is offered instead."""
    r = await client.post("/api/web/group/people", json={"email": "priya@example.com"}, headers=ga.as_user("ana"))
    assert r.status_code == 409
    err = r.json()["error"]
    assert (
        err["offer"] == "ask_only" and err["person"]["name"] == "Priya Nair" and err["person"]["home_group"] == "design"
    )
    async with db() as s:
        assert (await s.execute(select(GroupInvite))).first() is None
    lookup = (
        await client.post("/api/web/group/lookup", json={"email": "priya@example.com"}, headers=ga.as_user("ana"))
    ).json()
    assert lookup["kind"] == "existing" and lookup["person"]["home_group"] == "design"
    assert (await _audit(db, "group.lookup"))[-1].actor == "ana"


async def test_invite_accept_keeps_the_home_group(client, ga, db, svc):
    """ "Invite sent" + "Invite accepted": card for Ana, Kenji sees Invited; Ana joins design ask-only, home stays."""
    r = await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=ga.as_user("kenji"))
    assert r.status_code == 201
    invs = (await client.get("/api/web/group/members", headers=ga.as_user("kenji"))).json()["invites"]
    assert invs[0]["status"] == "pending" and invs[0]["person"] == "Ana Kovacs" and invs[0]["home_group"] == "platform"
    cards = (await client.get("/api/web/invites", headers=ga.as_user("ana"))).json()
    assert cards[0]["inviter"] == "Kenji Sato" and cards[0]["group"]["name"] == "design"
    assert cards[0]["home_group"] == "platform"
    r = await client.post(f"/api/web/invites/{cards[0]['id']}/accept", headers=ga.as_user("ana"))
    assert r.json()["membership"] == "ask_only"
    async with db() as s:
        assert (await s.get(Membership, ("ana", "g-design"))).kind == "ask_only"
        assert (await s.get(Membership, ("ana", "g-platform"))).kind == "home"
    assert (await client.get("/api/web/invites", headers=ga.as_user("ana"))).json() == []
    by_actor = {(a.actor, a.action) for a in await _audit(db) if a.group_id == "g-design"}
    assert {("kenji", "invite.create"), ("ana", "membership.join")} <= by_actor  # "Invite audited"


async def test_user_in_no_group_gets_the_invite_group_as_home(client, ga, db):
    """ "User in no group": the invite's group becomes the home group."""
    async with db() as s:
        far = datetime(2099, 1, 1, tzinfo=UTC)
        s.add(GroupInvite(group_id="g-design", invitee_user_id="lone", inviter_id="kenji", expires_at=far))
        await s.commit()
    card = (await client.get("/api/web/invites", headers=ga.as_user("lone"))).json()[0]
    r = await client.post(f"/api/web/invites/{card['id']}/accept", headers=ga.as_user("lone"))
    assert r.json()["membership"] == "home"
    async with db() as s:
        assert (await s.get(Membership, ("lone", "g-design"))).kind == "home"


async def test_suspended_user_cannot_accept(client, ga, db, svc):
    """ "Broken membership blocks accepting": "Your access is suspended", no membership change."""
    r = await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=ga.as_user("kenji"))
    iid = r.json()["invite_id"]
    await svc.suspend(ROOT, "ana")
    r = await client.post(f"/api/web/invites/{iid}/accept", headers=ga.as_user("ana"))
    assert r.status_code == 403 and r.json()["error"]["message"] == "Your access is suspended"
    async with db() as s:
        assert await s.get(Membership, ("ana", "g-design")) is None


async def test_declined_or_expired_then_invite_again_after_24_hours(client, ga, redis):
    """ "Invite declined or expired": Declined / Expired, invite again only after 24 hours."""
    h = ga.as_user("kenji")
    iid = (await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=h)).json()[
        "invite_id"
    ]
    assert (await client.post(f"/api/web/invites/{iid}/decline", headers=ga.as_user("ana"))).status_code == 204
    st = (await client.get("/api/web/group/members", headers=h)).json()["invites"][0]
    assert st["status"] == "declined" and st["invite_again_at"]
    r = await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=h)
    assert r.status_code == 409
    await _clock(redis, 25)
    r = await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=h)
    assert r.status_code == 201
    await _clock(redis, 25 + 7 * 24 + 1)  # never answered
    st = (await client.get("/api/web/group/members", headers=h)).json()["invites"][0]
    assert st["status"] == "expired"
    assert (await client.get("/api/web/invites", headers=ga.as_user("ana"))).json() == []


async def test_already_a_member_is_not_invited(client, ga):
    r = await client.post("/api/web/group/invites", json={"email": "priya@example.com"}, headers=ga.as_user("kenji"))
    assert r.status_code == 409 and r.json()["error"]["message"] == "Already in design"


async def test_withdraw_invite(client, ga, db):
    h = ga.as_user("kenji")
    iid = (await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=h)).json()[
        "invite_id"
    ]
    assert (await client.delete(f"/api/web/group/invites/{iid}", headers=ga.as_user("ana"))).status_code == 403
    assert (await client.delete(f"/api/web/group/invites/{iid}", headers=h)).status_code == 204
    assert (await client.post(f"/api/web/invites/{iid}/accept", headers=ga.as_user("ana"))).status_code == 404


async def test_remove_ask_only_member_but_not_a_home_member(client, ga, db):
    """ "Ask-only member removed" and "Home member cannot be removed"."""
    async with db() as s:
        s.add(Membership(user_id="ana", group_id="g-design", kind="ask_only"))
        await s.commit()
    h = ga.as_user("kenji")
    r = await client.delete("/api/web/group/members/priya", headers=h)
    assert r.status_code == 403 and r.json()["error"]["message"] == "Only an admin can remove a home member"
    assert (await client.delete("/api/web/group/members/ana", headers=h)).status_code == 204
    async with db() as s:
        assert await s.get(Membership, ("ana", "g-design")) is None
        assert (await s.get(Membership, ("ana", "g-platform"))).kind == "home"
    row = (await _audit(db, "membership.ask_only.remove"))[-1]
    assert row.source == "web (group admin)" and row.group_id == "g-design" and row.actor == "kenji"


async def test_home_group_change_refused(client, ga, db):
    r = await client.put("/api/web/group/members/ben/home", json={"group_id": "g-design"}, headers=ga.as_user("ana"))
    assert r.status_code == 403
    async with db() as s:
        assert (await s.get(Membership, ("ben", "g-platform"))).kind == "home"


# ------------------------------------------------------------------ settings (4.2, D6)


async def test_default_limit_and_spare_order_with_compare_token(client, ga, redis):
    h = ga.as_user("ana")
    st = (await client.get("/api/web/group", headers=h)).json()
    assert st["rules"]["highestLimit"] >= 50 and st["invite_link_lifetimes"] == ["1h", "1d", "7d"]
    r = await client.put("/api/web/group/settings", json={"token": st["token"], "defaultLimit": 40}, headers=h)
    assert r.status_code == 200 and r.json()["rules"]["defaultLimit"] == 40
    r = await client.put("/api/web/group/settings", json={"token": st["token"], "defaultLimit": 45}, headers=h)
    assert r.status_code == 409 and r.json()["error"]["message"] == "Changed by someone else, reload"
    token = (await client.get("/api/web/group", headers=h)).json()["token"]
    order = [
        {"key": "planType", "rank": ["unlimited", "subscription_window", "metered"]},
        {"key": "reset", "dir": "asc"},
    ]
    r = await client.put("/api/web/group/settings", json={"token": token, "spareOrder": order}, headers=h)
    assert r.status_code == 200 and r.json()["rules"]["spareOrder"] == order  # "Order saved"
    import json

    assert json.loads(await redis.get("kc:group:g-platform:rules"))["spareOrder"] == order


async def test_settings_refuse_other_rules_and_keys_not_allowed(client, ga, db, svc):
    h = ga.as_user("ana")
    st = (await client.get("/api/web/group", headers=h)).json()
    r = await client.put("/api/web/group/settings", json={"token": st["token"], "highestLimit": 100}, headers=h)
    assert r.status_code == 422  # only defaultLimit and spareOrder
    await svc.set_rules(ROOT, "g-platform", {**st["rules"], "sortKeys": ["reset", "headroom"]})
    st = (await client.get("/api/web/group", headers=h)).json()
    owner = [{"key": "owner", "rank": ["ben"]}, {"key": "reset", "dir": "asc"}]
    r = await client.put("/api/web/group/settings", json={"token": st["token"], "spareOrder": owner}, headers=h)
    assert r.status_code == 400  # "Key not allowed": the stored order is unchanged
    assert (await client.get("/api/web/group", headers=h)).json()["rules"]["spareOrder"] == st["rules"]["spareOrder"]
    r = await client.put("/api/web/group/settings", json={"token": st["token"], "defaultLimit": 99}, headers=h)
    assert r.status_code == 400  # above the highest limit


# ------------------------------------------------------------------ audit read and rate limits (4.4)


async def test_audit_shows_own_group_in_words(client, ga, db):
    """ "Own group only" and "Spare order change" (strategy names, no sort-key ids)."""
    h = ga.as_user("ana")
    st = (await client.get("/api/web/group", headers=h)).json()
    most_room = [{"key": "headroom", "dir": "desc"}]
    await client.put("/api/web/group/settings", json={"token": st["token"], "spareOrder": most_room}, headers=h)
    st = (await client.get("/api/web/group", headers=h)).json()
    back = {"token": st["token"], "spareOrder": st["default_order"]}
    await client.put("/api/web/group/settings", json=back, headers=h)
    await client.post("/api/web/group/invites", json={"email": "ana@example.com"}, headers=ga.as_user("kenji"))
    rows = (await client.get("/api/web/group/audit", headers=h)).json()
    assert rows[0]["action"] == "Spare order changed"
    assert (rows[0]["before"], rows[0]["after"]) == ("Most room left first", "Expiring tokens first")
    assert rows[0]["source"] == "web (group admin)" and rows[0]["actor"] == "Ana Kovacs"
    assert not any(r["action"] == "Invite sent" for r in rows)  # design's invite is not platform's
    text = str(rows)
    assert "headroom" not in text and "reset" not in text


async def test_twenty_first_invite_is_rate_limited(client, ga, db):
    """web-security "Too many invites": the 21st within an hour gets 429 with Retry-After and creates nothing."""
    h = ga.as_user("ana")
    for i in range(20):
        r = await client.post("/api/web/group/people", json={"email": f"p{i}@example.com"}, headers=h)
        assert r.status_code == 201
    r = await client.post("/api/web/group/people", json={"email": "p20@example.com"}, headers=h)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    async with db() as s:
        assert len((await s.execute(select(GroupInvite))).all()) == 20


async def test_sixty_first_other_write_is_rate_limited(client, ga):
    h = ga.as_user("ana")
    for _ in range(60):
        assert (
            await client.post("/api/web/group/lookup", json={"email": "x@example.com"}, headers=h)
        ).status_code == 200
    r = await client.post("/api/web/group/lookup", json={"email": "x@example.com"}, headers=h)
    assert r.status_code == 429 and r.headers["retry-after"]


async def test_audit_tried_first_reads_as_the_shared_sentence(client, ga):
    """Audit words come from the shared `spare_order.sentence` (the plugin's Groups page says the same)."""
    h = ga.as_user("ana")
    st = (await client.get("/api/web/group", headers=h)).json()
    pinned = [{"key": "owner", "rank": ["ben"]}, *st["default_order"]]
    r = await client.put("/api/web/group/settings", json={"token": st["token"], "spareOrder": pinned}, headers=h)
    assert r.status_code == 200, r.text
    rows = (await client.get("/api/web/group/audit", headers=h)).json()
    assert rows[0]["after"] == "Ben first, then expiring tokens first"


async def test_preview_validates_with_the_shared_order_check(client, ga):
    """The preview refuses an order the group may not use, with `identity.rules.validate_order`'s reason."""
    h = ga.as_user("ana")
    body = {"user_id": "ben", "model": "anthropic/claude-sonnet-4-5", "spareOrder": [{"key": "reset", "dir": "up"}]}
    r = await client.post("/api/web/group/preview", json=body, headers=h)
    assert r.status_code == 400 and "needs dir asc or desc" in r.json()["error"]["message"]


async def test_refused_rows_are_capped_per_user(client, ga, db):
    """Security review 3.3: a member hammering group-admin routes gets 403 every time, but at most 30 refused rows an
    hour reach the audit log (no audit flooding)."""
    h = ga.as_user("bob")
    for _ in range(35):
        assert (await client.get("/api/web/group/members", headers=h)).status_code == 403
    refused = [a for a in await _audit(db) if (a.after or {}).get("outcome") == "refused" and a.actor == "bob"]
    assert len(refused) == 30
