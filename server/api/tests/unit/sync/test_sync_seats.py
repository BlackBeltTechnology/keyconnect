"""L1: LiteLLM admin seats (identity "Only admins are LiteLLM internal users", litellm-admin "At most 5 admins")."""

from keyconnect_api.db.models import User
from keyconnect_api.identity.membership import ADMIN, Actor
from keyconnect_api.litellm_admin import seats

ROOT = Actor("adm1", "test")


async def _admins(people, n):
    await people.group("G1", "platform")
    for i in range(1, n + 1):
        await people.user(f"adm{i}", "G1", admin=True)  # one by one: grant time order adm1 < adm2 < ...


async def test_fifth_admin_gets_a_proxy_admin_user(people, fake_litellm):
    """E317 L1 half (5.32)."""
    await _admins(people, 5)
    assert sorted(fake_litellm.users) == [f"adm{i}" for i in range(1, 6)]
    assert {u["user_role"] for u in fake_litellm.users.values()} == {"proxy_admin"}


async def test_sixth_refused_until_a_seat_frees(people, svc, fake_litellm, sessions, caplog):
    """E318 / X133 L1 halves (5.33, 5.75): 6th refused and logged; removing #2 seats #6; never more than 5."""
    await _admins(people, 6)
    assert "adm6" not in fake_litellm.users and len(fake_litellm.users) == 5
    assert any("seats are full" in m for m in caplog.messages)
    async with sessions() as s:
        assert not await seats.seated(s, "adm6")
    await svc.remove_role(ROOT, "adm2", ADMIN)
    assert sorted(fake_litellm.users) == ["adm1", "adm3", "adm4", "adm5", "adm6"]
    async with sessions() as s:
        assert await seats.seated(s, "adm6") and not await seats.seated(s, "adm2")


async def test_member_never_gets_a_user_and_failed_delete_blocks_the_next_seat(
    people, svc, sync, fake_litellm, sessions
):
    """X132 L1 half (5.74) and G40: the next admin is seated only after the old user's delete succeeded."""
    await _admins(people, 6)
    await people.user("ben", "G1")
    assert "ben" not in fake_litellm.users
    fake_litellm.fail["/user/delete"] = 500
    await svc.remove_role(ROOT, "adm1", ADMIN)
    assert "adm6" not in fake_litellm.users and len(fake_litellm.users) == 5
    del fake_litellm.fail["/user/delete"]
    await sync.tick()
    assert sorted(fake_litellm.users) == ["adm2", "adm3", "adm4", "adm5", "adm6"]
    async with sessions() as s:
        assert (await s.get(User, "adm6")).litellm_user_id == "adm6"


async def test_seats_follow_granted_at_and_suspended_admins_hold_none(people, svc, fake_litellm, sessions):
    """D7: seat order is `roles.granted_at`; a suspended admin holds no seat and frees it."""
    await _admins(people, 6)
    await svc.suspend(ROOT, "adm3")
    assert sorted(fake_litellm.users) == ["adm1", "adm2", "adm4", "adm5", "adm6"]
    await svc.restore(ROOT, "adm3")
    async with sessions() as s:
        assert await seats.active_admins(s) == [f"adm{i}" for i in range(1, 7)]
