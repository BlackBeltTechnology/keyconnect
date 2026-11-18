"""L1: LiteLLM admin seats (identity "Only admins are LiteLLM internal users", litellm-admin "At most 5 admins")."""

from keyconnect_api.db.models import User
from keyconnect_api.litellm_admin import seats


async def _admins(sync, keycloak, n):
    keycloak.group("G1", "platform")
    for i in range(1, n + 1):
        keycloak.user(f"adm{i}", "G1", admin=True)
        await sync.user(f"adm{i}")  # one by one: grant time order adm1 < adm2 < ...


async def test_fifth_admin_gets_a_proxy_admin_user(sync, keycloak, fake_litellm):
    """E317 L1 half (5.32)."""
    await _admins(sync, keycloak, 5)
    assert sorted(fake_litellm.users) == [f"adm{i}" for i in range(1, 6)]
    assert {u["user_role"] for u in fake_litellm.users.values()} == {"proxy_admin"}


async def test_sixth_refused_until_a_seat_frees(sync, keycloak, fake_litellm, sessions, caplog):
    """E318 / X133 L1 halves (5.33, 5.75): 6th refused and logged; removing #2 seats #6; never more than 5."""
    await _admins(sync, keycloak, 6)
    assert "adm6" not in fake_litellm.users and len(fake_litellm.users) == 5
    assert any("seats are full" in m for m in caplog.messages)
    async with sessions() as s:
        assert not await seats.seated(s, "adm6")
    keycloak.user("adm2", "G1", admin=False)
    await sync.user("adm2")
    assert sorted(fake_litellm.users) == ["adm1", "adm3", "adm4", "adm5", "adm6"]
    async with sessions() as s:
        assert await seats.seated(s, "adm6") and not await seats.seated(s, "adm2")


async def test_member_never_gets_a_user_and_failed_delete_blocks_the_next_seat(sync, keycloak, fake_litellm, sessions):
    """X132 L1 half (5.74) and G40: the next admin is seated only after the old user's delete succeeded."""
    await _admins(sync, keycloak, 6)
    keycloak.user("ben", "G1")
    await sync.user("ben")
    assert "ben" not in fake_litellm.users
    fake_litellm.fail["/user/delete"] = 500
    keycloak.user("adm1", "G1", admin=False)
    await sync.user("adm1")
    assert "adm6" not in fake_litellm.users and len(fake_litellm.users) == 5
    del fake_litellm.fail["/user/delete"]
    await sync.full()
    assert sorted(fake_litellm.users) == ["adm2", "adm3", "adm4", "adm5", "adm6"]
    async with sessions() as s:
        assert (await s.get(User, "adm6")).litellm_user_id == "adm6"
