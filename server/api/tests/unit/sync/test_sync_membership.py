"""L1: membership service (keyconnect-owns-membership 1.2), its effects on LiteLLM teams/keys, sharing ties, own
accounts and the redis-kc mirror (membership, identity, litellm-admin).

Real Postgres (Docker), fakeredis, fake LiteLLM. One test per change, the lockout guards, the group admin role
ending with the home group, and a LiteLLM failure after the commit (the change stands, reconcile applies it).
"""

import json

import pytest
from keyconnect_api.db.models import (
    Account,
    ApiKey,
    AppEventRow,
    AuditEvent,
    Group,
    Membership,
    MembershipEffectPending,
    Role,
    User,
)
from keyconnect_api.errors import KeyConnectError
from keyconnect_api.identity import mirror, store, tenancy
from keyconnect_api.identity.membership import ADMIN, GROUP_ADMIN, LAST_ADMIN, Actor
from keyconnect_api.litellm_admin import keys as api_keys
from keyconnect_api.litellm_admin.client import LiteLLMError
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

BEN = Actor("ben", "LiteLLM plugin")


async def _key(sync, sessions, user_id="ana", name="laptop"):
    async with sessions() as s:
        home = await store.home_group(s, user_id)
        g = await s.get(Group, home)
        row, secret = await api_keys.create(
            s, sync.ll, user_id=user_id, group_id=g.id, team_id=g.litellm_team_id, name=name
        )
        await s.commit()
        return row, secret


async def _account(sessions, owner="ana", group="G1", label="Claude Max"):
    async with sessions() as s:
        a = Account(
            owner_id=owner,
            group_id=group,
            provider_id="anthropic",
            provider_version=1,
            family="claude",
            plan="subscription_window",
            label=label,
            provider_account_id=f"{owner}-{label}@x",
        )
        s.add(a)
        await s.commit()
        return a.id


async def _get(sessions, model, key):
    async with sessions() as s:
        return await s.get(model, key)


async def _resolve(sessions, user_id):
    async with sessions() as s:
        return await store.resolve(user_id, s)


async def _audit(sessions, object_id):
    async with sessions() as s:
        q = select(AuditEvent).where(AuditEvent.object_id == object_id).order_by(AuditEvent.id)
        return list((await s.execute(q)).scalars())


@pytest.fixture
def ties(monkeypatch):
    calls = []

    async def end_ties(session, user_id, reason):
        calls.append((user_id, reason))

    async def end_ties_with(session, user_id, group_id):
        calls.append((user_id, f"with:{group_id}"))

    real = tenancy._frozen
    fakes = {"end_ties": end_ties, "end_ties_with": end_ties_with}
    monkeypatch.setattr(tenancy, "_frozen", lambda m, n: fakes.get(n) or real(m, n))
    return calls


async def _drain(pubsub):
    for _ in range(50):  # a None can stand for a skipped subscribe confirmation, so read a fixed number
        m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.01)
        if m is not None:
            yield m


# ---------------------------------------------------------------------------------------------------------- groups
async def test_group_created_is_one_team_and_no_member_user(svc, fake_litellm, redis, sessions):
    gid = await svc.create_group(BEN, "research")
    (team,) = fake_litellm.teams.values()
    assert team["team_alias"] == "research" and team["metadata"] == {"kc_group_id": gid}
    assert fake_litellm.users == {}
    assert json.loads(await redis.get(keys.group_rules(group_id=gid)))  # realm defaults mirrored
    (e,) = await _audit(sessions, gid)
    assert (e.actor, e.action, e.source, e.after) == ("ben", "group.create", "LiteLLM plugin", {"name": "research"})


async def test_duplicate_group_name_refused(svc):
    await svc.create_group(BEN, "data")
    with pytest.raises(KeyConnectError, match="A group named Data already exists") as e:
        await svc.create_group(BEN, "Data")
    assert e.value.status == 409


async def test_double_clicked_create_group_is_one_group_and_a_409(svc, monkeypatch):
    """Both clicks pass the name check before either is stored: the unique index answers, as the same 409."""

    async def free(*_: object) -> None: ...

    await svc.create_group(BEN, "data")
    other = await svc.create_group(BEN, "research")
    monkeypatch.setattr(svc, "_name_free", free)
    for second in (svc.create_group(BEN, "data"), svc.rename_group(BEN, other, "data")):
        with pytest.raises(KeyConnectError, match="A group named data already exists") as e:
            await second
        assert e.value.status == 409


async def test_rename_keeps_the_team_members_and_keys(svc, people, fake_litellm, sessions):
    """Group renamed (membership): same members, keys and LiteLLM team."""
    await people.group("G1", "platform")
    await people.user("ana", "G1")
    k, _ = await _key(svc.sync, sessions)
    tid = (await _get(sessions, Group, "G1")).litellm_team_id
    await svc.rename_group(BEN, "G1", "core")
    assert list(fake_litellm.teams) == [tid] and fake_litellm.teams[tid]["team_alias"] == "core"
    assert (await _get(sessions, Group, "G1")).name == "core"
    assert (await _resolve(sessions, "ana")).group_id == "G1"
    assert fake_litellm.keys[k.token_hash]["team_id"] == tid


async def test_team_found_by_metadata_after_lost_commit(people, fake_litellm):
    fake_litellm.teams["team-x"] = {"team_id": "team-x", "team_alias": "platform", "metadata": {"kc_group_id": "G1"}}
    await people.group("G1", "platform")
    assert list(fake_litellm.teams) == ["team-x"]


async def test_deleted_group_shuts_the_tenant_down(svc, people, fake_litellm, redis, sessions, ties):
    """Deleting a group shuts its tenant down (identity): home members lose it (keys blocked, accounts paused, one
    notice per owner), ask-only members lose the membership, the group admin role ends."""
    await people.group("G1", "research")
    await people.group("G2", "data")
    await people.user("ana", "G1")
    await people.user("ben", "G1")
    await people.user("kenji", "G2", ask=("G1",))
    await svc.grant(BEN, "ana", GROUP_ADMIN)
    k, _ = await _key(svc.sync, sessions)
    a1, a2 = await _account(sessions), await _account(sessions, label="Claude Pro")
    assert sorted(await svc.delete_group(BEN, "G1")) == ["ana", "ben", "kenji"]
    assert (await _get(sessions, Group, "G1")).deleted_at is not None
    assert fake_litellm.keys[k.token_hash]["blocked"]
    assert (await _resolve(sessions, "ana")).group_id is None
    assert (await _resolve(sessions, "kenji")).group_id == "G2"
    async with sessions() as s:
        assert (await s.execute(select(Role).where(Role.user_id == "ana"))).first() is None
        assert (await s.execute(select(Membership).where(Membership.group_id == "G1"))).first() is None
        q = select(AppEventRow).where(AppEventRow.user_id == "ana", AppEventRow.type == "accounts.paused")
        notices = (await s.execute(q)).scalars().all()
    assert {(await _get(sessions, Account, a)).status for a in (a1, a2)} == {"paused"}
    assert len(notices) == 1 and len(notices[0].payload["account_ids"]) == 2
    assert await redis.get(keys.group_rules(group_id="G1")) is None
    assert ("ana", "group_change") in ties and ("kenji", "with:G1") in ties


# ------------------------------------------------------------------------------------------------------ home group
async def test_key_is_sk_kc_team_key_with_limits_and_only_hash_stored(people, svc, fake_litellm, sessions):
    """E326/E327/E328 L1 halves (5.41-5.43)."""
    await people.group("G1", "platform")
    await people.user("ana", "G1")
    row, secret = await _key(svc.sync, sessions)
    assert secret.startswith("sk-kc-") and len(secret) > 30
    (info,) = fake_litellm.keys.values()
    assert info["team_id"] == (await _get(sessions, Group, "G1")).litellm_team_id
    assert info["metadata"]["kc_user"] == "ana"
    assert (info["rpm_limit"], info["max_parallel_requests"]) == (120, 8)
    stored = await _get(sessions, ApiKey, row.id)
    assert stored.prefix == secret[:10] and secret not in json.dumps(
        {c: str(getattr(stored, c)) for c in ("prefix", "token_hash", "name")}
    )


async def test_value_collision_is_refused(people, svc, fake_litellm, sessions, monkeypatch):
    await people.group("G1", "platform")
    await people.user("ana", "G1")
    monkeypatch.setattr(api_keys.secrets, "token_urlsafe", lambda n: "fixed")
    await _key(svc.sync, sessions)
    fake_litellm.keys[next(iter(fake_litellm.keys))]["team_id"] = "someone-else"
    with pytest.raises(LiteLLMError):
        await _key(svc.sync, sessions, name="second")


async def test_move_updates_key_team_accounts_mirror_and_ends_ties(svc, people, fake_litellm, redis, sessions, ties):
    """Ana moves group (membership): keys in the new team, ties end, accounts move, mirror at once, one notice."""
    await people.group("G1", "platform")
    await people.group("G2", "data")
    await people.user("ana", "G1")
    k, _ = await _key(svc.sync, sessions)
    acc = await _account(sessions)
    pubsub = redis.pubsub()
    await pubsub.subscribe("kc:chan:keycache")
    t = await svc.set_home(BEN, "ana", "G2")
    assert (t.old_group, t.new_group) == ("G1", "G2")
    g2 = await _get(sessions, Group, "G2")
    assert fake_litellm.keys[k.token_hash]["team_id"] == g2.litellm_team_id
    assert not fake_litellm.keys[k.token_hash]["blocked"]
    assert (await _get(sessions, Account, acc)).group_id == "G2"
    assert await redis.hget(keys.account(account_id=str(acc)), "group") == "G2"
    assert ties == [("ana", "group_change")]
    assert await redis.smembers(keys.group_members(group_id="G2")) == {"ana"}
    assert await redis.smembers(keys.group_members(group_id="G1")) == set()
    assert (await redis.hgetall(keys.user(user_id="ana")))["group_id"] == "G2"
    msgs = [m async for m in _drain(pubsub)]
    assert any(json.loads(m["data"]).get("key_hash") == k.token_hash for m in msgs)
    async with sessions() as s:
        q = select(AppEventRow).where(AppEventRow.user_id == "ana", AppEventRow.type == "membership.changed")
        notes = [e.payload for e in (await s.execute(q)).scalars()]
    assert notes[-1] == {"group_id": "G2", "group_state": "one"} and notes.count(notes[-1]) == 1
    *_, e = await _audit(sessions, "ana")
    assert (e.actor, e.action, e.source) == ("ben", "membership.home", "LiteLLM plugin")
    assert (e.before["home_group"], e.after["home_group"]) == ("G1", "G2")


async def test_home_removed_suspends_then_restored(svc, people, fake_litellm, redis, sessions, ties):
    """Home group removed (membership): keys blocked, accounts paused; set again: unblocked, resumed, ties stay
    ended."""
    await people.group("G1", "platform")
    await people.user("ana", "G1")
    k1, _ = await _key(svc.sync, sessions)
    k2, _ = await _key(svc.sync, sessions, name="ci")
    acc = await _account(sessions)
    await svc.set_home(BEN, "ana", None)
    assert all(fake_litellm.keys[k.token_hash]["blocked"] for k in (k1, k2))
    assert (await _get(sessions, ApiKey, k1.id)).status == "suspended"
    assert (await _get(sessions, Account, acc)).status == "paused"
    assert await redis.hget(keys.account(account_id=str(acc)), "status") == "paused"
    assert (await redis.hgetall(keys.user(user_id="ana")))["group_state"] == "none"
    assert ties == [("ana", "group_change")]
    await svc.set_home(BEN, "ana", "G1")
    assert not any(fake_litellm.keys[k.token_hash]["blocked"] for k in (k1, k2))
    assert (await _get(sessions, Account, acc)).status == "active"
    assert ties == [("ana", "group_change")]  # nothing reopened, nothing ended twice


async def test_second_home_group_refused_in_the_db(people, sessions):
    await people.group("G1")
    await people.group("G2")
    await people.user("ana", "G1")
    async with sessions() as s:
        s.add(Membership(user_id="ana", group_id="G2", kind="home"))
        with pytest.raises(Exception, match="uq_memberships_home"):
            await s.commit()
    assert (await _resolve(sessions, "ana")).group_id == "G1"


async def test_ask_only_add_keeps_home_and_remove_ends_only_those_ties(svc, people, fake_litellm, sessions, ties):
    await people.group("G1", "platform")
    await people.group("G2", "design")
    await people.user("ana", "G1")
    k, _ = await _key(svc.sync, sessions)
    await svc.add_ask_only(BEN, "ana", "G2")
    r = await _resolve(sessions, "ana")
    assert r.group_id == "G1" and not fake_litellm.keys[k.token_hash]["blocked"]
    async with sessions() as s:
        assert await store.ask_groups(s, "ana") == {"G2"}
    with pytest.raises(KeyConnectError, match="home group"):
        await svc.add_ask_only(BEN, "ana", "G1")
    await svc.remove_ask_only(BEN, "ana", "G2")
    assert ties == [("ana", "with:G2")]
    assert (await _resolve(sessions, "ana")).group_id == "G1"


async def test_ask_only_of_the_new_home_becomes_the_home(svc, people, sessions):
    await people.group("G1")
    await people.group("G2")
    await people.user("ana", "G1", ask=("G2",))
    await svc.set_home(BEN, "ana", "G2")
    async with sessions() as s:
        assert (await store.snapshot(s, "ana")) == store.State(home="G2")


async def test_repeated_change_is_one_audit_and_no_effect(svc, people, sessions, ties):
    await people.group("G1")
    await people.user("ana", "G1")
    n = len(await _audit(sessions, "ana"))
    t = await svc.set_home(BEN, "ana", "G1")
    assert not t.changed and len(await _audit(sessions, "ana")) == n and ties == []


# ----------------------------------------------------------------------------------------------------------- roles
async def test_admin_role_granted_and_audited_in_words(svc, people, sessions):
    await people.group("G1", "design")
    await people.user("ben", admin=True)
    await people.user("kenji", "G1")
    await svc.grant(BEN, "kenji", GROUP_ADMIN)
    r = await _resolve(sessions, "kenji")
    assert r.group_admin_of == "G1" and not r.is_admin
    *_, e = await _audit(sessions, "kenji")
    assert (e.actor, e.source, e.before["role"], e.after["role"]) == (
        "ben",
        "LiteLLM plugin",
        "member",
        "group admin of design",
    )
    await svc.grant(BEN, "kenji", ADMIN)
    assert (await _resolve(sessions, "kenji")).is_admin


async def test_group_admin_needs_a_home_group(svc, people):
    await people.user("lea")
    with pytest.raises(KeyConnectError, match="home group first"):
        await svc.grant(BEN, "lea", GROUP_ADMIN)


async def test_group_admin_role_ends_with_the_home_group(svc, people, sessions):
    """Group admin moved (membership): the role ends in the same request and is audited."""
    await people.group("G1", "design")
    await people.group("G2", "platform")
    await people.user("kenji", "G1")
    await svc.grant(BEN, "kenji", GROUP_ADMIN)
    await svc.set_home(BEN, "kenji", "G2")
    r = await _resolve(sessions, "kenji")
    assert r.group_id == "G2" and r.group_admin_of is None
    *_, e = await _audit(sessions, "kenji")
    assert e.before["role"] == "group admin of design" and e.after["role"] == "member"


async def test_last_admin_cannot_remove_own_role(svc, people, sessions):
    await people.user("ben", admin=True)
    with pytest.raises(KeyConnectError, match=LAST_ADMIN) as e:
        await svc.remove_role(BEN, "ben", ADMIN)
    assert e.value.status == 409
    assert (await _resolve(sessions, "ben")).is_admin


async def test_last_admin_cannot_suspend_himself(svc, people, sessions):
    await people.user("ben", admin=True)
    with pytest.raises(KeyConnectError, match=LAST_ADMIN):
        await svc.suspend(BEN, "ben")
    assert (await _resolve(sessions, "ben")).enabled


async def test_second_admin_may_go_and_suspended_admins_do_not_count(svc, people, sessions):
    await people.user("ben", admin=True)
    await people.user("ana", admin=True)
    await people.user("cleo", admin=True, suspended=True)  # suspended while ben and ana were active
    await svc.remove_role(BEN, "ana", ADMIN)
    with pytest.raises(KeyConnectError, match=LAST_ADMIN):
        await svc.suspend(BEN, "ben")  # cleo is suspended: ben is the last active admin


# ------------------------------------------------------------------------------------------------------ suspension
async def test_suspend_blocks_keys_pauses_ends_sessions_and_restore_brings_back(
    svc, people, fake_litellm, redis, sessions, ties
):
    ended = []

    async def end_sessions(uid):
        ended.append(uid)

    svc.end_sessions = end_sessions
    await people.group("G1", "platform")
    await people.user("ben", admin=True)
    await people.user("bob", "G1")
    k, _ = await _key(svc.sync, sessions, "bob")
    acc = await _account(sessions, "bob")
    await svc.suspend(BEN, "bob")
    assert fake_litellm.keys[k.token_hash]["blocked"]
    assert (await _get(sessions, ApiKey, k.id)).status == "suspended"  # blocked, not revoked: restore brings it back
    assert (await _get(sessions, Account, acc)).status == "paused"
    assert ended == ["bob"] and ties == [("bob", "group_change")]
    assert (await redis.hgetall(keys.user(user_id="bob")))["enabled"] == "0"
    with pytest.raises(KeyConnectError, match="Your access is suspended"):
        from keyconnect_api import auth

        async with sessions() as s:
            await auth.resolve("bob", "web", None, s)
    await svc.restore(BEN, "bob")
    assert not fake_litellm.keys[k.token_hash]["blocked"]
    assert (await _get(sessions, Account, acc)).status == "active"
    assert ties == [("bob", "group_change")]


# ------------------------------------------------------------------------------------------- effects after commit
async def test_litellm_down_after_commit_change_stands_and_reconcile_applies(
    svc, people, fake_litellm, redis, sessions
):
    """LiteLLM down during a suspension (membership): the change stands and is read at once from the records; the
    failed key block is pending until the next reconcile run."""
    await people.group("G1", "platform")
    await people.user("ben", admin=True)
    await people.user("bob", "G1")
    k, _ = await _key(svc.sync, sessions, "bob")
    fake_litellm.fail["/key/block"] = 503
    t = await svc.suspend(BEN, "bob")  # answers: no exception
    assert not t.new_enabled
    assert not (await _resolve(sessions, "bob")).enabled
    assert (await redis.hgetall(keys.user(user_id="bob")))["enabled"] == "0"  # gateway refuses at once
    assert not fake_litellm.keys[k.token_hash].get("blocked")
    async with sessions() as s:
        (p,) = (await s.execute(select(MembershipEffectPending))).scalars()
    assert (p.object_type, p.object_id, p.attempts) == ("user", "bob", 1)
    await svc.sync.tick()  # still down: stays pending, attempts counted
    async with sessions() as s:
        (p,) = (await s.execute(select(MembershipEffectPending))).scalars()
    assert p.attempts == 2
    del fake_litellm.fail["/key/block"]
    await svc.sync.tick()
    assert fake_litellm.keys[k.token_hash]["blocked"]
    async with sessions() as s:
        assert (await s.execute(select(MembershipEffectPending))).first() is None


async def test_reconcile_converges_keys_without_a_pending_row(svc, people, fake_litellm, sessions):
    """A key row left active for a suspended user (pending row lost): reconcile still blocks it from the records."""
    await people.group("G1")
    await people.user("ben", admin=True)
    await people.user("bob", "G1")
    k, _ = await _key(svc.sync, sessions, "bob")
    async with sessions() as s:
        (await s.get(User, "bob")).status = "suspended"
        await s.commit()
    assert await svc.sync.converge_all() == ["bob"]
    assert fake_litellm.keys[k.token_hash]["blocked"]


async def test_group_team_failure_is_pending_and_retried(svc, fake_litellm, sessions):
    fake_litellm.fail["/team/new"] = 503
    gid = await svc.create_group(BEN, "research")
    assert fake_litellm.teams == {}
    fake_litellm.fail.pop("/team/new")
    await svc.sync.retry_pending()
    assert (await _get(sessions, Group, gid)).litellm_team_id in fake_litellm.teams


async def test_rehydrate_restores_lost_mirror(people, redis, sessions):
    await people.group("G1")
    await people.user("ana", "G1")
    await people.user("ben", admin=True)
    await redis.flushall()
    async with sessions() as s:
        assert await mirror.rehydrate(redis, s) == 2
    assert await redis.hgetall(keys.user(user_id="ana")) == {
        "group_id": "G1",
        "group_state": "one",
        "enabled": "1",
        "is_admin": "0",
    }
    assert (await redis.hgetall(keys.user(user_id="ben")))["is_admin"] == "1"
    assert await redis.smembers(keys.group_members(group_id="G1")) == {"ana"}
    assert await redis.get(keys.mirror_ready())


async def test_unknown_user_resolves_none(sessions):
    assert await _resolve(sessions, "nobody") is None


# ----------------------------------------------------------------------------------------------------- first admin
FIRST = "alice@example.com"


async def _sign_in(svc, uid, email, verified=True):
    return await svc.signed_in(
        uid, email=email, email_verified=verified, name=uid.title(), username=uid, first_admin_email=FIRST
    )


@pytest.mark.parametrize("email", ["alice@example.com", "Alice@Example.COM"])
async def test_first_admin_from_configuration(svc, sessions, email):
    """membership "First admin": a verified, case-insensitive match while no active admin exists."""
    t = await _sign_in(svc, "alice", email)
    assert t is not None and (await _resolve(sessions, "alice")).is_admin
    (e,) = [e for e in await _audit(sessions, "alice") if e.action == "role.grant"]
    assert (e.actor, e.source, e.after["role"]) == ("config", "configuration", "realm admin")
    async with sessions() as s:
        assert (await s.get(Role, ("alice", ADMIN))).granted_by == "config"


async def test_unverified_email_does_not_match(svc, sessions):
    assert await _sign_in(svc, "alice", FIRST, verified=False) is None
    r = await _resolve(sessions, "alice")
    assert not r.is_admin  # anyone can sign up with any email: it proves nothing until confirmed
    u = await _get(sessions, User, "alice")
    assert (u.email, u.email_verified) == (FIRST, False)


async def test_setting_ignored_while_an_active_admin_exists(svc, people, sessions):
    await people.user("ben", admin=True)
    assert await _sign_in(svc, "mallory", FIRST) is None
    assert not (await _resolve(sessions, "mallory")).is_admin


async def test_every_admin_suspended_first_admin_restored(svc, people, sessions):
    """membership "Every admin suspended": the configured person becomes an active realm admin again."""
    await people.user("alice", admin=True, email=FIRST)
    async with sessions() as s:  # a database restore left the only admin suspended
        (await s.get(User, "alice")).status = "suspended"
        await s.commit()
    t = await _sign_in(svc, "alice", FIRST)
    assert t is not None and not t.old_enabled and t.new_enabled
    r = await _resolve(sessions, "alice")
    assert r.is_admin and r.enabled
    *_, e = await _audit(sessions, "alice")
    assert e.source == "configuration"


async def test_no_setting_no_admin(svc, sessions):
    assert await svc.signed_in("alice", email=FIRST, email_verified=True, name="A", username="a") is None
    assert not (await _resolve(sessions, "alice")).is_admin


async def test_process_service_ends_sessions_through_the_security_layer(sync, monkeypatch):
    """2.3 wiring: the process membership service ends a suspended user's sessions with `devices.end_user`."""
    from keyconnect_api.identity import service
    from keyconnect_api.security import devices, runtime

    calls = []

    async def end_user(rt, uid):
        calls.append(uid)

    monkeypatch.setattr(devices, "end_user", end_user)
    monkeypatch.setattr(runtime, "get", lambda: "rt")
    service.set_sync(sync)
    try:
        await service.membership().end_sessions("bob")
    finally:
        service.set_sync(None)
    assert calls == ["bob"]


# ---------------------------------------------------------------------------------- operator / test CLI (jobs)
async def test_membership_cli_runs_the_service_with_audit_source_cli(sync, sessions, fake_litellm):
    """`python -m keyconnect_api.jobs membership ...`: the stack tests' and operators' seam into the membership
    service (same checks, effects and audit; actor "cli")."""
    from keyconnect_api.identity import cli, service

    service.set_sync(sync)
    try:
        out = await cli.run(["user", "ana", "--email", "ana@example.com", "--name", "Ana"])
        assert out == {"user": "ana"}
        gid = (await cli.run(["group-create", "platform"]))["group"]
        assert (await cli.run(["group-ensure", "Platform"]))["group"] == gid
        await cli.run(["home", "ana", gid])
        await cli.run(["grant", "ana", "keyconnect-admin"])
        r = await _resolve(sessions, "ana")
        assert (r.group_id, r.is_admin) == (gid, True)
        with pytest.raises(KeyConnectError, match=LAST_ADMIN):
            await cli.run(["suspend", "ana"])
        assert {(e.action, e.actor, e.source) for e in await _audit(sessions, "ana")} >= {
            ("membership.home", "cli", "cli"),
            ("role.grant", "cli", "cli"),
        }
        assert (await cli.run(["show", "ana"]))["home_group"] == gid
    finally:
        service.set_sync(None)
