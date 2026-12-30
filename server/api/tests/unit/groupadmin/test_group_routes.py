"""L1: `/api/web/group/*` (group-administration, identity, web-security; tasks 3.2, 3.3, 4.2, 4.4).

Scope from KeyConnect's records on every call: the group admin's home group only; a member, a user without a home
group, a request naming another group and an ask-only group are refused (403, written to the audit as refused).
Writes are membership-service calls or audited row changes with source "web (group admin)"; rate limits 20 new
users or invites and 60 other writes per hour."""

import pytest
from keyconnect_api.db.models import AuditEvent, InviteLink, Membership, Role, User
from keyconnect_api.errors import NEED_INVITE
from keyconnect_api.groupadmin import views
from keyconnect_api.identity.membership import Actor
from sqlalchemy import select

ROOT = Actor("boss", "test")
ONE_PERSON = {"lifetime": "7d", "max_uses": 1}
GROUP_GETS = ["/api/web/group", "/api/web/group/members", "/api/web/group/sharing", "/api/web/group/audit",
              "/api/web/group/preview-options"]  # fmt: skip
GROUP_WRITES = [
    ("PUT", "/api/web/group/settings", {"token": "t", "defaultLimit": 40}),
    ("DELETE", "/api/web/group/members/ben", None),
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
        assert (await s.execute(select(InviteLink))).first() is None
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
        assert (await s.execute(select(InviteLink))).first() is None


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
    with the home group change; the next group-admin call is 403; his live invite link still works."""
    r = await client.post("/api/web/invite-links", json=ONE_PERSON, headers=ga.as_user("kenji"))
    assert r.status_code == 201
    token = r.json()["url"].rsplit("/", 1)[1]
    await svc.set_home(ROOT, "kenji", "g-platform")
    async with db() as s:
        assert await s.get(Role, ("kenji", "keyconnect-group-admin")) is None
    row = (await _audit(db, "membership.home"))[-1]
    assert row.before["role"] == "group admin of design" and row.after["role"] == "member"
    assert (await client.get("/api/web/group/members", headers=ga.as_user("kenji"))).status_code == 403
    listed = (await client.get("/api/web/group/members", headers=ga.as_user("priya"))).status_code
    assert listed == 403
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("ana"))
    assert r.status_code == 200 and r.json() == {
        "group": {"id": "g-design", "name": "design"},
        "membership": "ask_only",
    }


async def test_role_removed_applies_on_the_next_request(client, ga, svc):
    assert (await client.get("/api/web/group", headers=ga.as_user("ana"))).status_code == 200
    await svc.remove_role(ROOT, "ana", "keyconnect-group-admin")
    assert (await client.get("/api/web/group", headers=ga.as_user("ana"))).status_code == 403


# ------------------------------------------------------------------ members (4.2, 4.3)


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


async def test_an_unconfirmed_email_is_marked(client, ga, db):
    """A sign-up's email is not confirmed by mail: the list says so."""
    async with db() as s:
        (await s.get(User, "bob")).email_verified = False
        await s.commit()
    body = (await client.get("/api/web/group/members", headers=ga.as_user("ana"))).json()
    by = {m["user_id"]: m["email_verified"] for m in body["members"]}
    assert by["bob"] is False and by["ben"] is True


@pytest.mark.parametrize("path", ["/api/web/group/lookup", "/api/web/group/people", "/api/web/group/invites"])
async def test_nobody_is_looked_up_or_invited_by_email(client, ga, path):
    r = await client.post(path, json={"email": "priya@example.com"}, headers=ga.as_user("ana"))
    assert r.status_code in (404, 405)


async def test_suspended_user_cannot_join(client, ga, db, svc):
    """ "Broken membership blocks accepting": "Your access is suspended", no membership change."""
    r = await client.post("/api/web/invite-links", json=ONE_PERSON, headers=ga.as_user("kenji"))
    token = r.json()["url"].rsplit("/", 1)[1]
    await svc.suspend(ROOT, "ana")
    r = await client.post(f"/api/web/invite-links/{token}/accept", headers=ga.as_user("ana"))
    assert r.status_code == 403 and r.json()["error"]["message"] == "Your access is suspended"
    async with db() as s:
        assert await s.get(Membership, ("ana", "g-design")) is None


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
    await client.post("/api/web/invite-links", json=ONE_PERSON, headers=ga.as_user("kenji"))
    rows = (await client.get("/api/web/group/audit", headers=h)).json()
    assert rows[0]["action"] == "Spare order changed"
    assert (rows[0]["before"], rows[0]["after"]) == ("Most room left first", "Expiring tokens first")
    assert rows[0]["source"] == "web (group admin)" and rows[0]["actor"] == "Ana Kovacs"
    assert not any(r["action"] == "Invite link created" for r in rows)  # design's link is not platform's
    text = str(rows)
    assert "headroom" not in text and "reset" not in text


def test_audit_words_for_yes_and_no():
    assert views._words({"status": "active", "admin": True}) == "status active, realm admin yes"


async def test_audit_names_changed_rules_like_the_sharing_rules_page(client, ga, svc):
    """Only what changed, never a stored field name."""
    h = ga.as_user("ana")
    rules = (await client.get("/api/web/group", headers=h)).json()["rules"]
    new = {"highestLimit": 60, "defaultLimit": 40, "biggestGift": 50, "askExpiryDays": 1, "spareMovable": False}
    new |= {"providerHighestLimit": {"anthropic": 50}, "sortKeys": ["reset", "headroom"]}
    await svc.set_rules(ROOT, "g-platform", {**rules, "defaultLimit": 50, "askExpiryDays": 7, "biggestGift": 50})
    await svc.set_rules(ROOT, "g-platform", {**rules, **new})
    row = (await client.get("/api/web/group/audit", headers=h)).json()[0]
    assert row["after"] == (
        "Highest limit 60%, Default limit 40%, Ask expiry 1 day, Highest for Anthropic 50%, "
        "Options for whose tokens are used first: Resets first, Most room left, "
        "Members may use shared tokens before their own: no"
    )
    assert row["before"].startswith("Highest limit 80%, Default limit 50%, Ask expiry 7 days, Options for")
    text = row["before"] + row["after"]
    assert not any(k in text for k in rules)


async def test_twenty_first_invite_is_rate_limited(client, ga, db):
    """web-security "Too many invites": the 21st within an hour gets 429 with Retry-After and creates nothing."""
    h = ga.as_user("ana")
    for _ in range(20):
        r = await client.post("/api/web/invite-links", json=ONE_PERSON, headers=h)
        assert r.status_code == 201
    r = await client.post("/api/web/invite-links", json=ONE_PERSON, headers=h)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    async with db() as s:
        assert len((await s.execute(select(InviteLink))).all()) == 20


async def test_sixty_first_other_write_is_rate_limited(client, ga):
    h = ga.as_user("ana")
    same = {"token": (await client.get("/api/web/group", headers=h)).json()["token"]}
    for _ in range(60):
        assert (await client.put("/api/web/group/settings", json=same, headers=h)).status_code == 200
    r = await client.put("/api/web/group/settings", json=same, headers=h)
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
