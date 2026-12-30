"""`jobs admin-password` (group-admins-and-admin-plugin D5): the operator's way to the first realm admin and out of a
forgotten admin password, without any mail."""

import types

import pytest
from keyconnect_api.errors import KeyConnectError
from keyconnect_api.identity import admin_password
from keyconnect_api.plugin import kc_users

EMAIL = "alice@example.org"


class Session:
    def __init__(self, rows):
        self.rows = rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    def add(self, row):
        self.rows.append(row)

    async def commit(self):
        return None


@pytest.fixture
def kc(monkeypatch):
    """A Keycloak with `users`; `calls` = the writes."""
    k = types.SimpleNamespace(users={}, calls=[], audit=[])

    async def get(rt, email):
        return k.users.get(email)

    async def create(rt, *, email, name, password):
        k.calls.append(("create", email))
        return "new"

    async def reset(rt, uid, password):
        k.calls.append(("reset", uid))

    async def drop(rt, uid):
        k.calls.append(("delete", uid))

    async def lost(rt, uid):
        k.calls.append(("second checks", uid))

    monkeypatch.setattr(kc_users, "remove_second_checks", lost)
    monkeypatch.setattr(kc_users, "get_by_email", get)
    monkeypatch.setattr(kc_users, "create_user", create)
    monkeypatch.setattr(kc_users, "set_temporary_password", reset)
    monkeypatch.setattr(kc_users, "delete_user", drop)
    k.rt = types.SimpleNamespace(
        settings=types.SimpleNamespace(first_admin_email=EMAIL, origin="https://kc.test"),
        db=lambda: Session(k.audit),
    )
    return k


async def test_fresh_install_makes_the_first_admin_from_the_setting(kc):
    r = await admin_password.run(kc.rt, [])
    assert r["email"] == EMAIL and r["account_created"] and len(r["temporary_password"]) == 16
    assert kc.calls == [("create", EMAIL)]
    (row,) = kc.audit
    assert (row.action, row.source, row.object_id) == ("user.temporary_password", "cli", "new")
    assert r["temporary_password"] not in str(row.after)


async def test_forgotten_password_of_a_confirmed_admin(kc):
    kc.users[EMAIL] = {"id": "u-1", "emailVerified": True}
    r = await admin_password.run(kc.rt, [EMAIL])
    assert kc.calls == [("reset", "u-1")] and not r["account_created"]


async def test_a_lost_phone_removes_the_old_second_checks(kc):
    kc.users[EMAIL] = {"id": "u-1", "emailVerified": True}
    await admin_password.run(kc.rt, ["--lost-second-check"])
    assert kc.calls == [("reset", "u-1"), ("second checks", "u-1")]
    assert kc.audit[0].after["second_check_removed"] is True


async def test_a_stranger_who_signed_up_with_the_admins_email_gets_nothing(kc):
    """The account is never blessed as it is: refused, or deleted with the stranger's password and passkeys."""
    kc.users[EMAIL] = {"id": "u-stranger", "emailVerified": False}
    with pytest.raises(KeyConnectError, match="--replace"):
        await admin_password.run(kc.rt, [])
    assert kc.calls == [] and kc.audit == []
    await admin_password.run(kc.rt, ["--replace"])
    assert kc.calls == [("delete", "u-stranger"), ("create", EMAIL)]


async def test_no_email_given_or_set(kc):
    kc.rt.settings.first_admin_email = ""
    with pytest.raises(KeyConnectError, match="KEYCONNECT_FIRST_ADMIN_EMAIL"):
        await admin_password.run(kc.rt, [])
