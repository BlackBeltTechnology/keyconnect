"""L1: membership store, sync effects, LiteLLM teams/keys and the redis-kc mirror (identity, litellm-admin).

Real Postgres (Docker), fakeredis, fake LiteLLM and Keycloak. L1 halves of the identity scenarios; the
L2 tasks run the same flows on the stack.
"""

import dataclasses
import json
import uuid

import pytest
from keyconnect_api.db.models import (
    Account,
    ApiKey,
    AppEventRow,
    AuditEvent,
    Group,
    GroupSharingRules,
    OperatorAlert,
    User,
)
from keyconnect_api.identity import mirror, store, tenancy
from keyconnect_api.litellm_admin import keys as api_keys
from keyconnect_api.litellm_admin.client import LiteLLMError
from keyconnect_plugin.ledger import keys
from sqlalchemy import func, select


async def _key(sync, sessions, user_id="ana", name="laptop"):
    async with sessions() as s:
        u = await s.get(User, user_id)
        g = await s.get(Group, u.group_id)
        row, secret = await api_keys.create(
            s, sync.ll, user_id=user_id, group_id=g.id, team_id=g.litellm_team_id, name=name
        )
        await s.commit()
        return row, secret


async def _account(sessions, owner="ana", group="G1"):
    async with sessions() as s:
        a = Account(
            owner_id=owner,
            group_id=group,
            provider_id="anthropic",
            provider_version=1,
            family="claude",
            plan="subscription_window",
            label="Claude Max",
            provider_account_id=f"{owner}@x",
        )
        s.add(a)
        await s.commit()
        return a.id


async def _get(sessions, model, key):
    async with sessions() as s:
        return await s.get(model, key)


@pytest.fixture
def ties(monkeypatch):
    calls = []

    async def end_ties(session, user_id, reason):
        calls.append((user_id, reason))

    real = tenancy._frozen
    monkeypatch.setattr(tenancy, "_frozen", lambda m, n: end_ties if n == "end_ties" else real(m, n))
    return calls


async def test_new_group_becomes_one_team_and_no_member_user(sync, keycloak, fake_litellm, redis, sessions):
    keycloak.group("G1", "research")
    keycloak.user("ana", "G1")
    await sync.full()
    assert len(fake_litellm.teams) == 1
    team = next(iter(fake_litellm.teams.values()))
    assert team["team_alias"] == "research" and team["metadata"] == {"kc_group_id": "G1"}
    assert fake_litellm.users == {}
    assert await redis.hgetall(keys.user(user_id="ana")) == {
        "group_id": "G1",
        "group_state": "one",
        "enabled": "1",
        "is_admin": "0",
    }
    assert await redis.smembers(keys.group_members(group_id="G1")) == {"ana"}


async def test_rename_keeps_team_and_two_syncs_keep_one_team(sync, keycloak, fake_litellm, sessions):
    """E304 L1 half (5.19)."""
    keycloak.group("G1", "platform")
    await sync.full()
    tid = (await _get(sessions, Group, "G1")).litellm_team_id
    keycloak.group("G1", "core")
    await sync.full()
    await sync.full()
    assert list(fake_litellm.teams) == [tid]
    assert fake_litellm.teams[tid]["team_alias"] == "core"
    assert (await _get(sessions, Group, "G1")).name == "core"


async def test_team_found_by_metadata_after_lost_commit(sync, keycloak, fake_litellm, sessions):
    fake_litellm.teams["team-x"] = {"team_id": "team-x", "team_alias": "platform", "metadata": {"kc_group_id": "G1"}}
    keycloak.group("G1", "platform")
    await sync.full()
    assert list(fake_litellm.teams) == ["team-x"]


async def test_key_is_sk_kc_team_key_with_limits_and_only_hash_stored(sync, keycloak, fake_litellm, sessions):
    """E326/E327/E328 L1 halves (5.41-5.43)."""
    keycloak.group("G1", "platform")
    keycloak.user("ana", "G1")
    await sync.full()
    row, secret = await _key(sync, sessions)
    assert secret.startswith("sk-kc-") and len(secret) > 30
    (info,) = fake_litellm.keys.values()
    assert info["team_id"] == (await _get(sessions, Group, "G1")).litellm_team_id
    assert info["metadata"]["kc_user"] == "ana"
    assert (info["rpm_limit"], info["max_parallel_requests"]) == (120, 8)
    stored = await _get(sessions, ApiKey, row.id)
    assert stored.prefix == secret[:10] and secret not in json.dumps(
        {c: str(getattr(stored, c)) for c in ("prefix", "token_hash", "name")}
    )


async def test_value_collision_is_refused(sync, keycloak, fake_litellm, sessions, monkeypatch):
    keycloak.group("G1", "platform")
    keycloak.user("ana", "G1")
    await sync.full()
    monkeypatch.setattr(api_keys.secrets, "token_urlsafe", lambda n: "fixed")
    await _key(sync, sessions)
    fake_litellm.keys[next(iter(fake_litellm.keys))]["team_id"] = "someone-else"
    with pytest.raises(LiteLLMError):
        await _key(sync, sessions, name="second")


async def test_second_group_suspends_then_one_group_restores(sync, keycloak, fake_litellm, redis, sessions, ties):
    """E136/E307/E309 L1 halves (3.33, 5.22, 5.24): block, pause + end ties; back to one: unblock, resume."""
    keycloak.group("G1", "platform")
    keycloak.group("G2", "research")
    keycloak.user("ben", "G1")
    await sync.full()
    k1, _ = await _key(sync, sessions, "ben", "laptop")
    k2, _ = await _key(sync, sessions, "ben", "ci")
    acc = await _account(sessions, "ben")
    keycloak.user("ben", "G1", "G2")
    await sync.user("ben")
    assert all(fake_litellm.keys[k.token_hash]["blocked"] for k in (k1, k2))
    assert (await _get(sessions, ApiKey, k1.id)).status == "suspended"
    assert (await _get(sessions, Account, acc)).status == "paused"
    assert await redis.hget(keys.account(account_id=str(acc)), "status") == "paused"  # the router's copy (8.24)
    assert ties == [("ben", "group_change")]
    assert (await redis.hgetall(keys.user(user_id="ben")))["group_state"] == "many"
    assert await redis.smembers(keys.group_members(group_id="G1")) == set()
    keycloak.user("ben", "G1")
    await sync.user("ben")
    assert not any(fake_litellm.keys[k.token_hash]["blocked"] for k in (k1, k2))
    assert (await _get(sessions, ApiKey, k2.id)).status == "active"
    assert (await _get(sessions, Account, acc)).status == "active"
    assert await redis.hget(keys.account(account_id=str(acc)), "status") == "active"
    assert ties == [("ben", "group_change")]  # nothing reopened, nothing ended twice


async def test_move_updates_key_team_accounts_and_mirror(sync, keycloak, fake_litellm, redis, sessions, ties):
    """Member moved to another group (identity)."""
    keycloak.group("G1", "platform")
    keycloak.group("G2", "data")
    keycloak.user("ana", "G1")
    await sync.full()
    k, _ = await _key(sync, sessions)
    acc = await _account(sessions)
    pubsub = redis.pubsub()
    await pubsub.subscribe("kc:chan:keycache")
    keycloak.user("ana", "G2")
    await sync.user("ana")
    g2 = await _get(sessions, Group, "G2")
    assert fake_litellm.keys[k.token_hash]["team_id"] == g2.litellm_team_id
    assert not fake_litellm.keys[k.token_hash]["blocked"]
    assert (await _get(sessions, Account, acc)).group_id == "G2"
    assert await redis.hget(keys.account(account_id=str(acc)), "group") == "G2"  # the router's copy (8.24)
    assert await redis.smembers(keys.group_accounts(group_id="G2")) == {str(acc)}
    assert await redis.smembers(keys.group_accounts(group_id="G1")) == set()
    assert ties == [("ana", "group_change")]
    assert await redis.smembers(keys.group_members(group_id="G2")) == {"ana"}
    assert await redis.smembers(keys.group_members(group_id="G1")) == set()
    msgs = [m async for m in _drain(pubsub)]
    assert any(json.loads(m["data"]).get("key_hash") == k.token_hash for m in msgs)


async def _drain(pubsub):
    for _ in range(50):  # a None can stand for a skipped subscribe confirmation, so read a fixed number
        m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.01)
        if m is not None:
            yield m


async def test_disable_revokes_keys(sync, keycloak, fake_litellm, sessions, ties):
    keycloak.group("G1", "platform")
    keycloak.user("ana", "G1")
    await sync.full()
    k, _ = await _key(sync, sessions)
    keycloak.user("ana", "G1", enabled=False)
    await sync.user("ana")
    await sync.drain()  # deleted in the background, after the block
    paths = [p for _, p, _ in fake_litellm.calls]
    assert paths.index("/key/block") < paths.index("/key/delete")
    assert k.token_hash not in fake_litellm.keys
    assert (await _get(sessions, ApiKey, k.id)).status == "revoked"


async def test_admin_actor_recorded_on_the_membership_audit(sync, keycloak, sessions, ties):
    """10.72 (X323) L1: a change made by Keycloak admin "adm-1" is audited with that admin as actor, source
    keycloak; without an actor (5-minute sync) the actor stays "keycloak"."""
    keycloak.group("G1", "platform")
    keycloak.group("G2", "data")
    keycloak.user("ana", "G1")
    await sync.full()
    keycloak.user("ana", "G2")
    await sync.user("ana", actor="adm-1")
    async with sessions() as s:
        q = select(AuditEvent).where(AuditEvent.object_id == "ana").order_by(AuditEvent.id)
        rows = [
            (e.actor, e.source, (e.before or {}).get("group_id"), e.after["group_id"])
            for e in (await s.execute(q)).scalars()
        ]
    assert rows == [("keycloak", "sync", None, "G1"), ("adm-1", "keycloak", "G1", "G2")]


async def test_replayed_event_rereads_current_state(sync, keycloak, sessions, ties):
    """X331 L1 half (5.101): a replay of "add Ana to platform" keeps her in "data"; one audit per move (X302)."""
    keycloak.group("G1", "platform")
    keycloak.group("G2", "data")
    keycloak.user("ana", "G1")
    await sync.full()
    keycloak.user("ana", "G2")
    await sync.user("ana")
    await sync.user("ana")  # duplicate delivery
    await sync.user("ana")  # replay of the old event: only re-reads
    assert (await _resolve(sessions, "ana")).group_id == "G2"
    async with sessions() as s:
        moves = (
            await s.execute(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.object_id == "ana", AuditEvent.after["group_id"].astext == "G2")
            )
        ).scalar()
    assert moves == 1
    assert ties == [("ana", "group_change")]
    async with sessions() as s:
        q = select(AppEventRow).where(AppEventRow.user_id == "ana", AppEventRow.type == "membership.changed")
        notes = [e.payload for e in (await s.execute(q)).scalars()]
    assert notes.count({"group_id": "G2", "group_state": "one"}) == 1  # Ana gets 1 notification for the move


async def _resolve(sessions, user_id):
    async with sessions() as s:
        return await store.resolve(user_id, s)


async def test_subgroup_counts_two_groups(sync, keycloak, sessions):
    keycloak.group("G1", "platform")
    keycloak.group("G3", "infra", parent="G1")
    keycloak.user("ana", "G3")
    keycloak.user("ben", "G1")
    await sync.full()
    assert (await _get(sessions, User, "ana")).group_state == "many"
    assert (await _get(sessions, User, "ben")).group_state == "one"


async def test_deleted_group_suspends_members_through_full_sync(sync, keycloak, fake_litellm, sessions, ties):
    """X304 L1 half (5.97): the event was lost; the full sync shuts the tenant down."""
    keycloak.group("G1", "research")
    keycloak.user("ana", "G1")
    await sync.full()
    k, _ = await _key(sync, sessions)
    del keycloak.groups_["G1"]
    keycloak.users["ana"] = dataclasses.replace(keycloak.users["ana"], group_paths={})  # gone with the group
    report = await sync.full()
    assert report.groups_deleted == ["G1"]
    assert (await _get(sessions, Group, "G1")).deleted_at is not None
    assert fake_litellm.keys[k.token_hash]["blocked"]
    assert (await _get(sessions, User, "ana")).group_state == "none"


async def test_invalid_rules_keep_last_valid_and_alert(sync, keycloak, redis, sessions):
    """E1011 (5.13 L1 half) and E1010: malformed values keep the last valid rules, log and alert."""
    keycloak.group("G1", "platform", sharing=json.dumps({"askExpiryDays": 5}))
    await sync.full()
    keycloak.group("G1", "platform", sharing=json.dumps({"askExpiryDays": 31}))
    report = await sync.full()
    assert "G1" in report.rule_errors
    assert (await _get(sessions, GroupSharingRules, "G1")).rules["askExpiryDays"] == 5
    assert json.loads(await redis.get(keys.group_rules(group_id="G1")))["askExpiryDays"] == 5
    async with sessions() as s:
        assert (await s.execute(select(func.count()).select_from(OperatorAlert))).scalar() == 1


async def test_keycloak_unreachable_changes_nothing(sync, keycloak, sessions):
    """X143 L1 half: Keycloak down during sync keeps the store."""
    from keyconnect_api.identity.keycloak import KeycloakUnavailable

    keycloak.group("G1", "platform")
    keycloak.user("ana", "G1")
    await sync.full()
    keycloak.down = True
    with pytest.raises(KeycloakUnavailable):
        await sync.full()
    assert (await _get(sessions, User, "ana")).group_id == "G1"


async def test_rehydrate_restores_lost_mirror(sync, keycloak, redis, sessions):
    """X301 L1 half (5.94): redis-kc lost its keys; rehydrate from Postgres, then ready."""
    keycloak.group("G1", "platform")
    keycloak.user("ana", "G1")
    await sync.full()
    await redis.flushall()
    async with sessions() as s:
        assert await mirror.rehydrate(redis, s) == 1
    assert (await redis.hgetall(keys.user(user_id="ana")))["group_id"] == "G1"
    assert await redis.smembers(keys.group_members(group_id="G1")) == {"ana"}
    assert await redis.get(keys.mirror_ready())


async def test_revoke_twice_calls_litellm_once(sync, keycloak, fake_litellm, sessions):
    """E332 L1 half (5.47)."""
    keycloak.group("G1", "platform")
    keycloak.user("ana", "G1")
    await sync.full()
    k, _ = await _key(sync, sessions)
    for _ in range(2):
        async with sessions() as s:
            await api_keys.revoke(s, sync.ll, None, await s.get(ApiKey, k.id))
            await s.commit()
    assert len(fake_litellm.writes("/key/block")) == 1
    assert fake_litellm.writes("/key/delete") == []  # the caller deletes in the background


async def test_revoke_with_litellm_down_keeps_key_active(sync, keycloak, fake_litellm, sessions):
    """X307 L1 half (5.100): never "Revoked" while the key still authenticates."""
    keycloak.group("G1", "platform")
    keycloak.user("ana", "G1")
    await sync.full()
    k, _ = await _key(sync, sessions)
    fake_litellm.fail["/key/block"] = 503
    async with sessions() as s:
        with pytest.raises(LiteLLMError):
            await api_keys.revoke(s, sync.ll, None, await s.get(ApiKey, k.id))
        await s.commit()
    assert (await _get(sessions, ApiKey, k.id)).status == "active"


async def test_unknown_user_resolves_none(sessions):
    async with sessions() as s:
        assert await store.resolve(str(uuid.uuid4()), s) is None


async def test_keycloak_unreachable_keeps_state_and_opens_one_alert(sync, keycloak, sessions):
    """X143 L1 half (5.85): Keycloak down during sync -> nothing changes, 1 open alert, resolved once back."""
    from keyconnect_api.db.models import GroupSharingRules, OperatorAlert
    from sqlalchemy import select

    keycloak.group("G1", "platform", sharing='{"highestLimit": 70}')
    keycloak.user("ana", "G1")
    assert await sync.tick() == 300
    keycloak.down = True
    assert await sync.tick() == 30
    assert await sync.tick() == 30

    async def alerts():
        async with sessions() as s:
            q = select(OperatorAlert).where(OperatorAlert.incident == "keycloak_unreachable")
            return list((await s.execute(q)).scalars())

    assert [a.resolved_at for a in await alerts()] == [None]
    async with sessions() as s:
        assert (await s.get(GroupSharingRules, "G1")).rules["highestLimit"] == 70
    keycloak.down = False
    await sync.tick()
    assert all(a.resolved_at is not None for a in await alerts())


async def test_member_stored_before_joining_a_group_resolves_with_the_group_at_once(
    sync, keycloak, sessions, monkeypatch
):
    """CI run 45202266925: a full sync stored the new user between "user created" and "added to a group" in
    Keycloak; resolve kept answering "needs exactly one group" until the next sync. A stored user without exactly
    one group is re-read from Keycloak (at most every 30 s per user)."""
    from keyconnect_api import auth
    from keyconnect_api.identity import service as identity_service

    keycloak.group("G1", "platform")
    keycloak.user("ana")  # created, no group yet
    await sync.full()
    assert (await _get(sessions, User, "ana")).group_state == "none"
    keycloak.user("ana", "G1")  # the admin adds the group; no event, no sync yet
    monkeypatch.setattr(store, "sessions", lambda: sessions)  # the api's own session factory
    identity_service.set_sync(sync)
    try:
        auth._reread.clear()
        p = await auth.resolve("ana", "web", None)
        assert p.group_state == "one" and p.group_id == "G1"
        keycloak.user("ana")  # removed again: within 30 s no second Keycloak read
        assert (await auth.resolve("ana", "web", None)).group_id == "G1"
    finally:
        identity_service.set_sync(None)


async def test_group_reread_never_holds_a_request_behind_a_long_sync(sync, keycloak, sessions, monkeypatch):
    """Review of cd1ed51 (contract: bounded): the re-read takes the sync lock, which a full sync or reconcile can
    hold for minutes. The request waits at most REREAD_WAIT_S and answers from the store; the re-read finishes in
    the background and the next request has the group."""
    import asyncio

    from keyconnect_api import auth
    from keyconnect_api.identity import service as identity_service

    keycloak.group("G1", "platform")
    keycloak.user("ana")
    await sync.full()
    keycloak.user("ana", "G1")
    monkeypatch.setattr(store, "sessions", lambda: sessions)
    identity_service.set_sync(sync)
    try:
        auth._reread.clear()
        async with sync.lock:  # a long full sync holds the lock
            p = await asyncio.wait_for(auth.resolve("ana", "web", None), timeout=auth.REREAD_WAIT_S + 2)
            assert p.group_state == "none"  # answered from the store, not blocked
        for _ in range(50):  # lock released: the background re-read completes
            await asyncio.sleep(0.05)
            if (await _get(sessions, User, "ana")).group_state == "one":
                break
        assert (await auth.resolve("ana", "web", None)).group_id == "G1"
    finally:
        identity_service.set_sync(None)


async def test_group_rereads_queue_at_most_reread_queue_tasks(sync, keycloak, sessions, monkeypatch):
    """Doubt review (cycle 3): behind a long sync every grouped-late user would park one re-read on the lock and
    stampede Keycloak when it is released; at most REREAD_QUEUE wait, the rest answer from the store at once."""
    import asyncio

    from keyconnect_api import auth
    from keyconnect_api.identity import service as identity_service

    monkeypatch.setattr(auth, "REREAD_QUEUE", 2)
    monkeypatch.setattr(auth, "REREAD_WAIT_S", 0.05)
    keycloak.group("G1", "platform")
    for u in ("ana", "ben", "cid"):
        keycloak.user(u)
    await sync.full()
    monkeypatch.setattr(store, "sessions", lambda: sessions)
    identity_service.set_sync(sync)
    try:
        auth._reread.clear()
        async with sync.lock:
            for u in ("ana", "ben", "cid"):
                assert (await auth.resolve(u, "web", None)).group_state == "none"
            assert len(auth._rereading) == 2
        await asyncio.gather(*list(auth._rereading))
    finally:
        identity_service.set_sync(None)


# ------------------------------------------------------------------ ask across teams (identity "Home group")
async def test_home_group_keeps_keys_with_a_second_group(sync, keycloak, fake_litellm, redis, sessions, ties):
    keycloak.group("G1", "platform")
    keycloak.group("G2", "design")
    keycloak.user("ana", "G1")
    await sync.full()
    k, _ = await _key(sync, sessions, "ana")
    keycloak.user("ana", "G1", "G2", home="/platform")
    await sync.user("ana")
    assert not fake_litellm.keys[k.token_hash]["blocked"]
    assert (await _get(sessions, ApiKey, k.id)).status == "active"
    assert ties == []
    async with sessions() as s:
        r = await store.resolve("ana", s)
    assert (r.group_state, r.group_id) == ("one", "G1")
    assert (await redis.hgetall(keys.user(user_id="ana")))["group_id"] == "G1"
    async with sessions() as s:
        assert await store.ask_groups(s, "ana") == {"G2"}


async def test_losing_an_ask_only_group_ends_only_those_ties(sync, keycloak, sessions, ties, monkeypatch):
    calls = []

    async def end_ties_with(session, user_id, group_id):
        calls.append((user_id, group_id))

    real = tenancy._frozen
    monkeypatch.setattr(tenancy, "_frozen", lambda m, n: end_ties_with if n == "end_ties_with" else real(m, n))
    keycloak.group("G1", "platform")
    keycloak.group("G2", "design")
    keycloak.user("ana", "G1", "G2", home="/platform")
    await sync.full()
    keycloak.user("ana", "G1", home="/platform")
    await sync.user("ana")
    assert calls == [("ana", "G2")]
    assert ties == []  # the home group's ties stay


async def test_removing_the_home_attribute_suspends(sync, keycloak, fake_litellm, sessions, ties):
    keycloak.group("G1", "platform")
    keycloak.group("G2", "design")
    keycloak.user("ana", "G1", "G2", home="/platform")
    await sync.full()
    k, _ = await _key(sync, sessions, "ana")
    keycloak.user("ana", "G1", "G2")
    await sync.user("ana")
    assert fake_litellm.keys[k.token_hash]["blocked"]
    assert ties == [("ana", "group_change")]


async def test_home_change_is_a_group_change(sync, keycloak, sessions, ties):
    keycloak.group("G1", "platform")
    keycloak.group("G2", "design")
    keycloak.user("ana", "G1", "G2", home="/platform")
    await sync.full()
    keycloak.user("ana", "G1", "G2", home="/design")
    await sync.user("ana")
    assert ties == [("ana", "group_change")]
    async with sessions() as s:
        assert (await store.resolve("ana", s)).group_id == "G2"


async def test_spare_order_is_mirrored_and_a_bad_order_keeps_the_last(sync, keycloak, redis, sessions):
    """Change group-admins-and-admin-plugin 2.2: the effective spare order reaches redis-kc with the group rules; an
    order using a key the group may not use is rejected and the last valid order stays (litellm-admin)."""
    order = [{"key": "planType", "rank": ["unlimited"]}, {"key": "reset", "dir": "asc"}]
    keycloak.group("G1", "platform", sharing=json.dumps({"spareOrder": order}))
    await sync.full()
    assert json.loads(await redis.get(keys.group_rules(group_id="G1")))["spareOrder"] == order
    keycloak.group("G1", "platform", sharing=json.dumps({"sortKeys": ["reset"], "spareOrder": order}))
    report = await sync.full()
    assert "G1" in report.rule_errors
    assert json.loads(await redis.get(keys.group_rules(group_id="G1")))["spareOrder"] == order
    keycloak.group("G2", "data")
    await sync.full()
    assert json.loads(await redis.get(keys.group_rules(group_id="G2")))["spareOrder"] == rules_defaults()["spareOrder"]


def rules_defaults():
    from keyconnect_api.identity import rules

    return rules.DEFAULTS
