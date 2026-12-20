"""Plugin Groups page APIs (admin-plugin "Groups page", "Clamp preview before saving lower bounds", "Realm admin
does not edit the order", "Appoint group admins from the plugin", "Invite link maximum"; litellm-admin "Sharing rules
validation"; tasks 6.2, 8.7, 8.13). Writes go through the membership service, source "LiteLLM plugin"."""

import json
import types
import uuid

import pytest
from keyconnect_api.db import models
from keyconnect_api.routes.plugin import groups as groups_mod
from sqlalchemy import select


@pytest.fixture
async def boss(ws, db, client, keycloak, msvc, pl):
    await pl.person(db, "u-boss", "g-platform", "Ben Okafor", admin=True)
    return await pl.login(client, keycloak)


async def audit_rows(db, action: str) -> list[models.AuditEvent]:
    async with db() as s:
        q = select(models.AuditEvent).where(models.AuditEvent.action == action).order_by(models.AuditEvent.id)
        return list((await s.execute(q)).scalars())


async def test_groups_listed_with_members_admins_and_rules(db, boss, pl):
    await pl.person(db, "u-ana", "g-platform", "Ana Kovacs", group_admin=True)
    await pl.person(db, "u-kenji", "g-design", "Kenji Mori", ask=("g-platform",))
    r = await boss.get("/groups")
    assert r.status_code == 200
    by = {g["name"]: g for g in r.json()}
    assert set(by) == {"platform", "design"}
    p = by["platform"]
    assert p["members"] == 2 and p["ask_only"] == 1 and p["admins"] == ["u-ana"]
    assert p["rules"]["highestLimit"] == 80 and p["rules"]["spareOrder"][0] == {"key": "reset", "dir": "asc"}
    assert p["order_is_default"] is True and p["token"]


async def test_group_created_renamed_and_duplicate_refused(db, boss, pl):
    """Scenarios "Group created", "Duplicate group name"."""
    await pl.group(db, "g-data", "data")
    r = await boss.send("POST", "/groups", {"name": "research"})
    assert r.status_code == 200 and r.json()["name"] == "research"
    gid = r.json()["id"]
    dup = await boss.send("POST", "/groups", {"name": "data"})
    assert dup.status_code == 409 and dup.json()["error"]["message"] == "A group named data already exists"
    assert (await boss.send("PATCH", f"/groups/{gid}", {"name": "labs"})).status_code == 200
    names = {g["name"] for g in (await boss.get("/groups")).json()}
    assert "labs" in names and "research" not in names
    assert [a.source for a in await audit_rows(db, "group.create")] == ["LiteLLM plugin"]


async def test_group_delete_confirms_members_and_accounts_first(db, boss, pl):
    """Scenario "Group deleted": the confirmation names members and accounts, then the tenant shuts down."""
    await pl.person(db, "u-a", "g-research")
    await pl.person(db, "u-b", "g-research")
    await pl.account(db, "u-a", "g-research", "Claude Pro")
    imp = await boss.get("/groups/g-research/impact")
    assert imp.json() == {"members": 2, "ask_only": 0, "accounts": 1}
    assert (await boss.send("DELETE", "/groups/g-research")).status_code == 200
    async with db() as s:
        assert (await s.get(models.Group, "g-research")).deleted_at is not None
        homes = (await s.execute(select(models.Membership).where(models.Membership.group_id == "g-research"))).all()
    assert homes == []


async def test_invalid_rule_refused_with_the_range(db, boss):
    """Scenario "Invalid value refused" / litellm-admin "Malformed attribute"."""
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    r = await boss.send(
        "PUT", "/groups/g-platform/rules", {"rules": {**g["rules"], "highestLimit": 73}, "token": g["token"]}
    )
    assert r.status_code == 400 and r.json()["error"]["message"] == "Use a multiple of 5 between 10 and 100"
    assert await audit_rows(db, "group.rules") == []


async def test_rules_saved_audited_mirrored(db, boss, redis):
    """Scenario "Save bar" + "Rule change is picked up": validated, audited, redis-kc updated before the answer."""
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    r = await boss.send(
        "PUT", "/groups/g-platform/rules", {"rules": {**g["rules"], "askExpiryDays": 14}, "token": g["token"]}
    )
    assert r.status_code == 200, r.text
    rows = await audit_rows(db, "group.rules")
    assert rows[-1].source == "LiteLLM plugin" and rows[-1].after["askExpiryDays"] == 14
    mirrored = json.loads(await redis.get("kc:group:g-platform:rules"))
    assert mirrored["askExpiryDays"] == 14


async def test_rules_write_with_a_stale_token_gets_409(db, boss):
    """D6 compare token: a second save over someone else's change is refused."""
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    ok = await boss.send(
        "PUT", "/groups/g-platform/rules", {"rules": {**g["rules"], "askExpiryDays": 10}, "token": g["token"]}
    )
    assert ok.status_code == 200
    late = await boss.send(
        "PUT", "/groups/g-platform/rules", {"rules": {**g["rules"], "askExpiryDays": 12}, "token": g["token"]}
    )
    assert late.status_code == 409 and late.json()["error"]["message"] == "Changed by someone else, reload"


async def test_option_in_use_cannot_be_removed(db, boss):
    """Scenario "Option in use cannot be removed" / litellm-admin "Allowed keys narrowed"."""
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    order = [{"key": "owner", "rank": ["u-boss"]}, {"key": "reset", "dir": "asc"}]
    r1 = await boss.send(
        "PUT", "/groups/g-platform/rules", {"rules": {**g["rules"], "spareOrder": order}, "token": g["token"]}
    )
    assert r1.status_code == 200
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    keys = [k for k in g["rules"]["sortKeys"] if k != "owner"]
    r = await boss.send(
        "PUT", "/groups/g-platform/rules", {"rules": {**g["rules"], "sortKeys": keys}, "token": g["token"]}
    )
    assert r.status_code == 400
    assert r.json()["error"]["message"] == (
        "The group's current order uses Try first. Keep it allowed, or reset the order to the default."
    )


async def test_reset_order_to_default(db, boss):
    """Scenario "Order belongs to the group admin": the realm admin only resets."""
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    order = [{"key": "headroom", "dir": "desc"}]
    await boss.send(
        "PUT", "/groups/g-platform/rules", {"rules": {**g["rules"], "spareOrder": order}, "token": g["token"]}
    )
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    assert g["order_is_default"] is False
    r = await boss.send("POST", "/groups/g-platform/order/reset", {"token": g["token"]})
    assert r.status_code == 200
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    assert g["order_is_default"] is True


async def test_clamp_preview_lists_lowered_limits(db, boss, pl):
    """Scenario "Lower highest share": Johnny's 70% Claude Max is listed as 70% to 60% before saving."""
    await pl.person(db, "u-johnny", "g-platform", "Johnny Reyes")
    await pl.account(db, "u-johnny", "g-platform", "Claude Max", limit_pct=70)
    g = {x["name"]: x for x in (await boss.get("/groups")).json()}["platform"]
    rules = {**g["rules"], "highestLimit": 60, "defaultLimit": 50, "biggestGift": 50}
    r = await boss.send("POST", "/groups/g-platform/rules/preview", {"rules": rules})
    assert r.status_code == 200, r.text
    assert r.json()["clamps"] == ["Johnny Reyes's Claude Max limit 70% to 60%"]
    async with db() as s:  # nothing written by the preview
        a = (await s.execute(select(models.Account))).scalar_one()
    assert a.limit_pct == 70
    assert (
        await boss.send("PUT", "/groups/g-platform/rules", {"rules": rules, "token": g["token"]})
    ).status_code == 200
    async with db() as s:
        a = (await s.execute(select(models.Account))).scalar_one()
    assert a.limit_pct == 60


async def test_appoint_and_remove_group_admin(db, boss, pl):
    """Scenarios "Group admin appointed", "Not a home member"."""
    await pl.person(db, "u-ana", "g-platform", "Ana Kovacs")
    await pl.person(db, "u-kenji", "g-design", "Kenji Mori", ask=("g-platform",))
    r = await boss.send("POST", "/groups/g-platform/admins", {"user_id": "u-ana"})
    assert r.status_code == 200, r.text
    async with db() as s:
        assert (await s.get(models.Role, ("u-ana", "keyconnect-group-admin"))).group_id == "g-platform"
    bad = await boss.send("POST", "/groups/g-platform/admins", {"user_id": "u-kenji"})
    assert bad.status_code == 409 and bad.json()["error"]["message"] == "Kenji Mori's home group is design"
    assert (await boss.send("DELETE", "/groups/g-platform/admins/u-ana")).status_code == 200
    async with db() as s:
        assert await s.get(models.Role, ("u-ana", "keyconnect-group-admin")) is None
    assert [a.source for a in await audit_rows(db, "role.grant")] == ["LiteLLM plugin"]


async def test_plugin_write_burst_gets_429(db, boss):
    """admin-plugin "Write burst": the 61st write in a minute gets 429 with Retry-After and is not applied."""
    for i in range(60):
        assert (await boss.send("POST", "/groups", {"name": f"g{i}"})).status_code == 200
    r = await boss.send("POST", "/groups", {"name": "g60"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert "g60" not in {g["name"] for g in (await boss.get("/groups")).json()}


class FakeLinks:
    """Stream A's `groupadmin.links` interface (stubbed here; A owns storage and rules)."""

    def __init__(self):
        self.max_days, self.links, self.calls = 7, {}, []

    async def get_max_days(self, session):
        return self.max_days

    async def set_max_days(self, session, actor, days):
        self.calls.append(("max", actor.source, days))
        self.max_days = days
        return days

    def lifetimes_allowed(self, max_days):
        return [x for x, d in (("1h", 0), ("1d", 1), ("7d", 7), ("14d", 14), ("30d", 30)) if d <= max_days]

    async def list_links(self, session, group_id, now):
        return [dict(v["row"]) for v in self.links.values() if v["group_id"] == group_id]

    async def create_link(self, session, actor, group_id, lifetime, max_uses, now, origin):
        lid = uuid.uuid4()
        row = {
            "id": str(lid),
            "made_by": {"user_id": actor.user_id, "name": "Ben", "former": False},
            "created_at": "2026-01-01T00:00:00Z",
            "expires_at": "2026-01-08T00:00:00Z",
            "max_uses": max_uses,
            "uses": 0,
            "status": "live",
        }
        self.links[lid] = {"group_id": group_id, "row": row}
        self.calls.append(("create", actor.source, group_id, lifetime, max_uses))
        return types.SimpleNamespace(id=lid, group_id=group_id), f"{origin}/join/tok"

    async def get_link(self, session, link_id):
        v = self.links.get(link_id)
        return types.SimpleNamespace(id=link_id, group_id=v["group_id"]) if v else None

    async def revoke_link(self, session, actor, link, now):
        self.links[link.id]["row"]["status"] = "revoked"
        self.calls.append(("revoke", actor.source, str(link.id)))


@pytest.fixture
def links(monkeypatch):
    fake = FakeLinks()
    monkeypatch.setattr(groups_mod, "_links", lambda: fake)
    return fake


async def test_invite_links_listed_created_revoked(db, boss, links):
    """Scenario "Invite links listed" and "Invite link from People" (any group, shown once)."""
    r = await boss.send("POST", "/groups/g-platform/links", {"lifetime": "7d", "max_uses": 50})
    assert r.status_code == 200 and r.json()["url"] == "https://kc.test/join/tok"
    listed = (await boss.get("/groups/g-platform/links")).json()
    assert len(listed) == 1 and listed[0]["max_uses"] == 50
    lid = listed[0]["id"]
    assert (await boss.send("DELETE", f"/links/{lid}")).status_code == 200
    assert links.calls[-1] == ("revoke", "LiteLLM plugin", lid)
    assert (await boss.send("DELETE", f"/links/{uuid.uuid4()}")).status_code == 404


async def test_invite_link_maximum_read_and_saved(db, boss, links):
    """admin-plugin "Invite link maximum": saved at once, audited by A's call, lifetimes follow."""
    r = await boss.get("/invite-link-max")
    assert r.json() == {"days": 7, "lifetimes": ["1h", "1d", "7d"]}
    r = await boss.send("PUT", "/invite-link-max", {"days": 1})
    assert r.status_code == 200 and r.json() == {"days": 1, "lifetimes": ["1h", "1d"]}
    assert links.calls[-1] == ("max", "LiteLLM plugin", 1)
    assert (await boss.send("PUT", "/invite-link-max", {"days": 3})).status_code == 422


async def test_invite_link_maximum_real_storage_cuts_plugin_links(db, boss):
    """8.13 with the real `groupadmin.links` (no stub): saved, audited as the plugin, 422 above it, live links kept."""
    live = await boss.send("POST", "/groups/g-platform/links", {"lifetime": "7d", "max_uses": 5})
    assert live.status_code == 200, live.text
    before = (await boss.get("/groups/g-platform/links")).json()[0]["expires_at"]
    r = await boss.send("PUT", "/invite-link-max", {"days": 1})
    assert r.json() == {"days": 1, "lifetimes": ["1h", "1d"]}
    assert (await boss.get("/invite-link-max")).json()["days"] == 1
    too_long = await boss.send("POST", "/groups/g-platform/links", {"lifetime": "7d", "max_uses": 5})
    assert too_long.status_code == 422
    assert (await boss.send("POST", "/groups/g-platform/links", {"lifetime": "1d", "max_uses": 5})).status_code == 200
    listed = (await boss.get("/groups/g-platform/links")).json()
    assert len(listed) == 2 and before in {x["expires_at"] for x in listed}
    rows = await audit_rows(db, "invite_links.max_days")
    assert [(a.source, a.before, a.after) for a in rows] == [("LiteLLM plugin", {"days": 7}, {"days": 1})]


async def test_rules_saved_before_newer_fields_get_the_defaults(db, boss, pl):
    """An upgraded install: rules stored before sortKeys/spareMovable existed. The plugin's Groups page reads
    rules["sortKeys"]; missing fields take the realm defaults (litellm-admin "Sharing rules validation")."""
    await pl.person(db, "u-ana", "g-platform", "Ana Kovacs")
    old = {
        "highestLimit": 70,
        "defaultLimit": 50,
        "biggestGift": 50,
        "leftoverMargin": 10,
        "askExpiryDays": 7,
        "providerHighestLimit": {},
        "spareOrder": [{"key": "reset", "dir": "asc"}],
    }
    async with db() as s:
        await s.merge(models.GroupSharingRules(group_id="g-platform", rules=old, valid=True))
        await s.commit()
    r = await boss.get("/groups")
    rules = {g["name"]: g for g in r.json()}["platform"]["rules"]
    assert rules["highestLimit"] == 70
    assert rules["sortKeys"] == list(groups_mod.sharing_rules.DEFAULTS["sortKeys"]) and rules["spareMovable"] is True
