"""Plugin People page APIs (admin-plugin "People page", "People drawer manages membership and roles", "Add people
from the plugin", "Temporary passwords are guarded", "First run creates the first group"; tasks 6.15, 8.7, 8.10)."""

import time

import pytest
from keyconnect_api.db import models
from keyconnect_api.routes.plugin import people as people_mod
from sqlalchemy import delete, select


@pytest.fixture
async def boss(ws, db, client, keycloak, msvc, pl):
    await pl.person(db, "u-boss", "g-platform", "Ben Okafor", admin=True)
    await pl.person(db, "u-ana", "g-platform", "Ana Kovacs")
    await pl.person(db, "u-bob", "g-platform", "Bob Lindqvist")
    await pl.group(db, "g-data", "data")
    await pl.group(db, "g-design", "design")
    return await pl.login(client, keycloak)


async def audit_rows(db, action):
    async with db() as s:
        q = select(models.AuditEvent).where(models.AuditEvent.action == action).order_by(models.AuditEvent.id)
        return list((await s.execute(q)).scalars())


async def add_key(db, uid, name="laptop", status="active"):
    import uuid

    async with db() as s:
        k = models.ApiKey(
            user_id=uid, group_id="g-platform", name=name, prefix="sk-kc-Ab", token_hash=uuid.uuid4().hex, status=status
        )
        s.add(k)
        await s.commit()
        return k.id


class FakeKC:
    """keyconnect_api.plugin.kc_users (Keycloak admin through kc-sessions), stubbed for L1."""

    def __init__(self, existing=()):
        self.existing, self.created, self.reset = set(existing), [], []
        self.calls, self.down = [], False

    temporary_password = staticmethod(__import__("keyconnect_api.plugin.kc_users").plugin.kc_users.temporary_password)

    async def find_by_email(self, rt, email):
        return "kc-existing" if email.lower() in self.existing else None

    async def create_user(self, rt, *, email, name, password):
        self.created.append((email, name, password))
        return "kc-new-user"

    async def set_temporary_password(self, rt, user_id, password):
        self.reset.append((user_id, password))

    async def remove_second_checks(self, rt, user_id):
        self.calls.append(("passkeys", user_id))

    async def sign_out(self, rt, user_id):
        if self.down:
            raise people_mod.KeycloakUnavailable("down")
        self.calls.append(("sign out", user_id))


class FakeMail:
    def __init__(self, on=True):
        self.on, self.sent = on, []

    def configured(self, settings):
        return self.on

    async def send(self, settings, to, subject, body):
        self.sent.append((to, subject, body))
        return self.on


@pytest.fixture
def kc(monkeypatch):
    fake = FakeKC(existing={"lea@example.com"})
    monkeypatch.setattr(people_mod, "kc_users", fake)
    return fake


@pytest.fixture
def mail(monkeypatch):
    fake = FakeMail()
    monkeypatch.setattr(people_mod, "_mail", lambda: fake)
    return fake


async def test_people_lists_members_only(db, boss, pl):
    """People lists every member with home, ask-only groups, role, status, counts; no signed-up person without a
    group (D21: no waiting list)."""
    await pl.person(db, "u-lea", None, "Lea Roth")
    await pl.person(db, "u-kenji", "g-design", "Kenji Mori", ask=("g-platform",), group_admin=True)
    await add_key(db, "u-bob")
    await pl.account(db, "u-bob", "g-platform", "Claude Pro")
    r = await boss.get("/people")
    by = {p["id"]: p for p in r.json()}
    assert "u-lea" not in by
    k = by["u-kenji"]
    assert k["home"] == {"id": "g-design", "name": "design"}
    assert k["ask_only"] == [{"id": "g-platform", "name": "platform"}]
    assert k["roles"] == ["group-admin"] and by["u-boss"]["roles"] == ["admin"] and k["status"] == "active"
    assert by["u-bob"]["keys"] == 1 and by["u-bob"]["accounts"] == 1
    assert by["u-bob"]["email"] == "u-bob@example.com"


async def test_admin_without_a_group_is_listed_and_picks_one(db, boss):
    """The first admin of a seeded server: groups exist, nobody is in one. They see themselves and choose."""
    async with db() as s:
        await s.execute(delete(models.Membership))
        await s.commit()
    (me,) = (await boss.get("/people")).json()
    assert (me["id"], me["home"], me["roles"]) == ("u-boss", None, ["admin"])
    assert (await boss.send("PUT", "/people/u-boss/home", {"group_id": "g-data"})).status_code == 200
    (me,) = (await boss.get("/people")).json()
    assert me["home"] == {"id": "g-data", "name": "data"}


async def test_person_drawer_details(db, boss, pl):
    await add_key(db, "u-bob")
    await add_key(db, "u-bob", "old", status="revoked")
    await pl.account(db, "u-bob", "g-platform", "Claude Pro")
    d = (await boss.get("/people/u-bob")).json()
    assert [k["name"] for k in d["keys"]] == ["laptop"] and d["accounts"][0]["label"] == "Claude Pro"
    assert d["gifts"] == [] and d["name"] == "Bob Lindqvist"


async def test_home_change_confirmed_with_its_effects(db, boss, pl):
    """Scenario "Move confirmed": the impact names gifts, keys and accounts before the change."""
    await add_key(db, "u-ana")
    await pl.account(db, "u-ana", "g-platform", "Claude Max")
    imp = (await boss.get("/people/u-ana/impact", params={"home": "g-data"})).json()
    assert imp == {"gifts": 0, "keys": 1, "accounts": ["Claude Max"], "group": "data"}
    assert (await boss.send("PUT", "/people/u-ana/home", {"group_id": "g-data"})).status_code == 200
    async with db() as s:
        m = (await s.execute(select(models.Membership).where(models.Membership.user_id == "u-ana"))).scalar_one()
    assert (m.group_id, m.kind) == ("g-data", "home")
    assert (await audit_rows(db, "membership.home"))[-1].source == "LiteLLM plugin"


async def test_ask_only_groups_added_and_removed(db, boss):
    """Scenario "Drawer edit stays put" (API half): one group at a time."""
    assert (await boss.send("POST", "/people/u-ana/ask", {"group_id": "g-design"})).status_code == 200
    assert (await boss.get("/people/u-ana")).json()["ask_only"] == [{"id": "g-design", "name": "design"}]
    assert (await boss.send("POST", "/people/u-ana/ask", {"group_id": "g-platform"})).status_code == 409
    assert (await boss.send("DELETE", "/people/u-ana/ask/g-design")).status_code == 200
    assert (await boss.get("/people/u-ana")).json()["ask_only"] == []


async def test_roles_granted_and_removed(db, boss):
    assert (await boss.send("POST", "/people/u-ana/roles", {"role": "group-admin"})).status_code == 200
    assert (await boss.send("POST", "/people/u-ana/roles", {"role": "admin"})).status_code == 200
    assert (await boss.get("/people/u-ana")).json()["roles"] == ["admin", "group-admin"]
    assert (await boss.send("DELETE", "/people/u-ana/roles/admin")).status_code == 200
    assert (await boss.send("POST", "/people/u-ana/roles", {"role": "owner"})).status_code == 422


async def test_suspend_and_restore(db, boss):
    """Scenario "Leaver": suspended, then "Restore"."""
    assert (await boss.send("POST", "/people/u-bob/suspend")).status_code == 200
    assert (await boss.get("/people/u-bob")).json()["status"] == "suspended"
    assert (await boss.send("POST", "/people/u-bob/restore")).status_code == 200
    assert (await boss.get("/people/u-bob")).json()["status"] == "active"
    assert [a.source for a in await audit_rows(db, "user.suspend")] == ["LiteLLM plugin"]


async def test_revoke_all_keys(db, boss, msvc):
    """Scenario "Stolen laptop": every key stops on every server (block + cache bust), Bob notified, one audit row."""
    k1, k2 = await add_key(db, "u-bob"), await add_key(db, "u-bob", "desktop")
    r = await boss.send("POST", "/people/u-bob/revoke-keys")
    assert r.status_code == 200 and r.json()["revoked"] == 2
    async with db() as s:
        assert {(await s.get(models.ApiKey, k)).status for k in (k1, k2)} == {"revoked"}
        ev = (await s.execute(select(models.AppEventRow).where(models.AppEventRow.user_id == "u-bob"))).scalars()
        assert "key.revoked" in [e.type for e in ev]
    assert len([c for c in msvc.calls if c[1] == "/key/block"]) == 2
    assert len(await audit_rows(db, "keys.revoke_all")) == 1


async def test_pause_all_accounts(db, boss, pl):
    a1 = await pl.account(db, "u-bob", "g-platform", "Claude Pro")
    a2 = await pl.account(db, "u-bob", "g-platform", "GPT", provider="chatgpt")
    r = await boss.send("POST", "/people/u-bob/pause-accounts")
    assert r.status_code == 200 and r.json()["paused"] == 2
    async with db() as s:
        assert {(await s.get(models.Account, a)).status for a in (a1, a2)} == {"paused"}


async def test_add_person_with_a_temporary_password(db, boss, kc, mail):
    """Scenario "Add one person with a temporary password": home group, password once, one audit row."""
    r = await boss.send(
        "POST", "/people", {"name": "Nina Berg", "email": "nina.berg@example.com", "home_group_id": "g-design"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user_id"] == "kc-new-user" and len(body["temporary_password"]) >= 14
    assert kc.created == [("nina.berg@example.com", "Nina Berg", body["temporary_password"])]
    async with db() as s:
        u = await s.get(models.User, "kc-new-user")
        m = await s.get(models.Membership, ("kc-new-user", "g-design"))
    assert u.email == "nina.berg@example.com" and m.kind == "home"
    (row,) = await audit_rows(db, "user.add")
    assert row.source == "LiteLLM plugin" and "password" not in str(row.after).lower()
    assert body["temporary_password"] not in str(row.after)
    assert [x[1] for x in mail.sent] == ["Your KeyConnect account"]


async def test_add_person_guards(db, boss, kc, mail):
    """Duplicate email in KeyConnect, existing Keycloak account: 409, nothing created."""
    dup = await boss.send("POST", "/people", {"name": "A", "email": "U-ANA@example.com", "home_group_id": "g-data"})
    assert dup.status_code == 409
    assert dup.json()["error"]["message"] == "Someone with this email is already in KeyConnect."
    kca = await boss.send("POST", "/people", {"name": "Lea", "email": "lea@example.com", "home_group_id": "g-data"})
    assert kca.status_code == 409
    assert kca.json()["error"]["message"] == "This person already has an account. Send them an invite link instead."
    assert kc.created == []


async def test_add_person_needs_a_fresh_sign_in(db, client, keycloak, msvc, pl, kc, mail):
    """Scenario "Old admin session": a gate sign-in 2 hours old gets 401 with the re-sign-in address."""
    await pl.person(db, "u-boss", "g-platform", "Ben", admin=True)
    old = await pl.login(client, keycloak, auth_time=int(time.time()) - 7200)
    r = await old.send("POST", "/people", {"name": "N", "email": "n@example.com", "home_group_id": "g-platform"})
    assert r.status_code == 401 and "fresh=1" in r.json()["error"]["sign_in_url"]
    r = await old.send("POST", "/people/u-boss/temporary-password")
    assert r.status_code == 401
    r = await old.send("POST", "/people/u-boss/remove-passkeys")
    assert r.status_code == 401
    assert kc.created == [] and kc.reset == [] and kc.calls == []


async def test_temporary_password_for_a_member_not_an_admin(db, boss, kc, mail):
    """Scenarios "Lost temporary password" and "Another realm admin"."""
    await boss.send("POST", "/people/u-ana/roles", {"role": "admin"})
    r = await boss.send("POST", "/people/u-ana/temporary-password")
    assert r.status_code == 403
    assert r.json()["error"]["message"] == "An admin's password is reset on the server (see the deploy guide)"
    r = await boss.send("POST", "/people/u-bob/temporary-password")
    assert r.status_code == 200 and kc.reset == [("u-bob", r.json()["temporary_password"])]
    allowed = {p["id"]: p["can_reset_sign_in"] for p in (await boss.get("/people")).json()}
    assert allowed["u-ana"] is False and allowed["u-bob"] is True  # the page hides what would be refused
    assert mail.sent[-1][1] == "An admin set a new password for your KeyConnect account"
    assert len(await audit_rows(db, "user.temporary_password")) == 1


async def test_lost_device_removes_passkeys_and_signs_out(db, boss, kc, mail, monkeypatch):
    """Scenario "Lost device"; never for a realm admin; a failed step is not reported as done."""
    ended = []

    async def end_user(rt, user_id):
        ended.append(user_id)

    monkeypatch.setattr(people_mod.devices, "end_user", end_user)
    await boss.send("POST", "/people/u-ana/roles", {"role": "admin"})
    r = await boss.send("POST", "/people/u-ana/remove-passkeys")
    assert r.status_code == 403 and kc.calls == [] and ended == []
    kc.down = True
    r = await boss.send("POST", "/people/u-bob/remove-passkeys")
    assert r.status_code == 503 and ended == []
    assert await audit_rows(db, "user.passkeys_removed") == []
    kc.down, kc.calls = False, []
    r = await boss.send("POST", "/people/u-bob/remove-passkeys")
    assert r.status_code == 200 and kc.calls == [("passkeys", "u-bob"), ("sign out", "u-bob")] and ended == ["u-bob"]
    assert mail.sent[-1][1] == "An admin removed the passkeys of your KeyConnect account"
    assert len(await audit_rows(db, "user.passkeys_removed")) == 1
    assert (await boss.send("POST", "/people/u-nobody/remove-passkeys")).status_code == 404


async def test_first_group_becomes_the_admins_home(db, client, keycloak, msvc, pl):
    """Scenario "Fresh install": creating the first group makes it the realm admin's home group."""
    await pl.person(db, "u-first", None, "First Admin", admin=True)
    first = await pl.login(client, keycloak, sub="u-first")
    r = await first.send("POST", "/groups", {"name": "team", "make_home": True})
    assert r.status_code == 200
    async with db() as s:
        m = (await s.execute(select(models.Membership).where(models.Membership.user_id == "u-first"))).scalar_one()
    assert m.kind == "home" and m.group_id == r.json()["id"]


async def test_mail_off_still_adds(db, boss, kc, monkeypatch):
    off = FakeMail(on=False)
    monkeypatch.setattr(people_mod, "_mail", lambda: off)
    r = await boss.send("POST", "/people", {"name": "Nina", "email": "nina@example.com", "home_group_id": "g-data"})
    assert r.status_code == 200 and r.json()["mailed"] is False


async def test_without_the_mail_module_the_person_is_still_added(db, boss, kc, monkeypatch):
    def missing():
        raise ModuleNotFoundError("keyconnect_api.mail")

    monkeypatch.setattr(people_mod, "_mail", missing)
    r = await boss.send("POST", "/people", {"name": "Nina", "email": "nina2@example.com", "home_group_id": "g-data"})
    assert r.status_code == 200 and r.json()["mailed"] is False
