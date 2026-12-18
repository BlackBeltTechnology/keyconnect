"""L1: reconcile of KeyConnect keys and teams (litellm-admin)."""

from datetime import UTC, datetime, timedelta

from keyconnect_api.db.models import ApiKey, AuditEvent, GateAccessLog, Group, OperatorAlert
from keyconnect_api.identity import store
from keyconnect_api.identity.membership import Actor
from keyconnect_api.litellm_admin import keys as api_keys
from keyconnect_api.litellm_admin.reconcile import UNKNOWN_ADMIN, reconcile
from sqlalchemy import select


async def _setup(sync, people, sessions):
    await people.group("G1", "platform")
    await people.user("ben", "G1")
    async with sessions() as s:
        g = await s.get(Group, "G1")
        row, _ = await api_keys.create(
            s, sync.ll, user_id="ben", group_id="G1", team_id=g.litellm_team_id, name="laptop"
        )
        await s.commit()
        return row


async def _age(sessions, row):
    """Created a minute ago: older than any reconcile pass's key list."""
    async with sessions() as s:
        k = await s.get(ApiKey, row.id)
        k.created_at = datetime.now(UTC) - timedelta(minutes=1)
        await s.commit()
    return row


async def _run(sync, sessions):
    async with sessions() as s:
        report = await reconcile(s, sync.ll)
        await s.commit()
        return report


async def _audit(sessions, action):
    async with sessions() as s:
        return list((await s.execute(select(AuditEvent).where(AuditEvent.action == action))).scalars())


async def test_raised_rpm_is_put_back_with_attributed_actor(sync, people, fake_litellm, sessions):
    """P106 / X151 L1 halves (5.51, 5.93): restored to 120; actor from the gate log within 2 minutes."""
    row = await _setup(sync, people, sessions)
    edit = datetime.now(UTC)
    fake_litellm.keys[row.token_hash].update(rpm_limit=500, updated_at=edit.isoformat())
    async with sessions() as s:
        s.add(
            GateAccessLog(
                user_id="adm1",
                host="gateway.example.com",
                method="POST",
                path="/key/update",
                at=edit - timedelta(seconds=119),
            )
        )
        await s.commit()
    report = await _run(sync, sessions)
    assert report.restored == [str(row.id)]
    assert fake_litellm.keys[row.token_hash]["rpm_limit"] == 120
    (ev,) = await _audit(sessions, "reconcile.restore")
    assert (ev.actor, ev.before, ev.after) == ("adm1", {"rpm_limit": 500}, {"rpm_limit": 120})


async def test_unmatched_edit_is_unknown_admin(sync, people, fake_litellm, sessions):
    row = await _setup(sync, people, sessions)
    edit = datetime.now(UTC)
    fake_litellm.keys[row.token_hash].update(max_parallel_requests=50, updated_at=edit.isoformat())
    async with sessions() as s:
        s.add(
            GateAccessLog(
                user_id="adm1", host="gateway.example.com", method="GET", path="/", at=edit - timedelta(seconds=121)
            )
        )
        await s.commit()
    await _run(sync, sessions)
    (ev,) = await _audit(sessions, "reconcile.restore")
    assert ev.actor == UNKNOWN_ADMIN


async def test_two_admins_in_the_window_is_unknown_admin(sync, people, fake_litellm, sessions):
    """E3017 (10.50): Ben at t-1:00 and Ana at t+0:30 -> unknown; one admin with several requests -> that admin."""
    row = await _setup(sync, people, sessions)
    edit = datetime.now(UTC)
    fake_litellm.keys[row.token_hash].update(rpm_limit=500, updated_at=edit.isoformat())
    async with sessions() as s:
        for uid, dt in (("ben-adm", -60), ("ana-adm", 30)):
            s.add(
                GateAccessLog(
                    user_id=uid,
                    host="gateway.example.com",
                    method="POST",
                    path="/key/update",
                    at=edit + timedelta(seconds=dt),
                )
            )
        await s.commit()
    await _run(sync, sessions)
    (ev,) = await _audit(sessions, "reconcile.restore")
    assert ev.actor == UNKNOWN_ADMIN
    async with sessions() as s:
        await s.execute(GateAccessLog.__table__.delete().where(GateAccessLog.user_id == "ana-adm"))
        s.add(
            GateAccessLog(
                user_id="ben-adm", host="gateway.example.com", method="GET", path="/", at=edit + timedelta(seconds=10)
            )
        )
        await s.commit()
    edit2 = edit + timedelta(seconds=1)
    fake_litellm.keys[row.token_hash].update(rpm_limit=400, updated_at=edit2.isoformat())
    await _run(sync, sessions)
    assert [e.actor for e in await _audit(sessions, "reconcile.restore")][-1] == "ben-adm"


async def test_admin_unblock_of_suspended_key_is_reverted(sync, svc, people, fake_litellm, sessions):
    """X150 L1 half (5.92)."""
    row = await _setup(sync, people, sessions)
    await svc.set_home(Actor("adm", "test"), "ben", None)  # no home group -> suspended
    fake_litellm.keys[row.token_hash]["blocked"] = False
    await _run(sync, sessions)
    assert fake_litellm.keys[row.token_hash]["blocked"] is True


async def test_admin_deleted_key_is_revoked_not_recreated(sync, people, fake_litellm, sessions):
    """F108 L1 half (5.63): two reconciles, key stays Revoked, no /key/generate."""
    row = await _age(sessions, await _setup(sync, people, sessions))
    del fake_litellm.keys[row.token_hash]
    generated = len(fake_litellm.writes("/key/generate"))
    await _run(sync, sessions)
    await _run(sync, sessions)
    async with sessions() as s:
        assert (await s.get(ApiKey, row.id)).status == "revoked"
    assert len(fake_litellm.writes("/key/generate")) == generated
    assert len(await _audit(sessions, "reconcile.key_deleted")) == 1


async def test_revoked_key_still_in_litellm_is_blocked_and_deleted(sync, people, fake_litellm, sessions):
    """A revoked key whose background delete never finished (restart, LiteLLM down): the next reconcile
    blocks it again if an admin unblocked it and deletes it in the background; not treated as foreign."""
    row = await _setup(sync, people, sessions)
    async with sessions() as s:
        await api_keys.revoke(s, sync.ll, None, await s.get(ApiKey, row.id))
        await s.commit()
    fake_litellm.keys[row.token_hash]["blocked"] = False
    blocks = len(fake_litellm.writes("/key/block"))
    report = await sync.reconcile()
    assert report.pending_delete == [row.token_hash] and report.foreign_keys == []
    assert len(fake_litellm.writes("/key/block")) == blocks + 1
    await sync.drain()
    assert row.token_hash not in fake_litellm.keys
    assert (await sync.reconcile()).pending_delete == []


async def test_foreign_key_and_team_are_blocked_audited_alerted(sync, people, fake_litellm, sessions):
    """X140 L1 half (5.82)."""
    await _setup(sync, people, sessions)
    fake_litellm.keys["foreign"] = {"token": "foreign", "team_id": None, "blocked": False, "metadata": {}}
    fake_litellm.keys["ui"] = {"token": "ui", "team_id": "litellm-dashboard", "blocked": False, "metadata": {}}
    fake_litellm.teams["t-foreign"] = {"team_id": "t-foreign", "team_alias": "rogue", "metadata": {}}
    report = await _run(sync, sessions)
    assert report.foreign_keys == ["foreign"] and report.foreign_teams == ["t-foreign"]
    assert fake_litellm.keys["foreign"]["blocked"] and not fake_litellm.keys["ui"]["blocked"]
    assert fake_litellm.teams["t-foreign"]["blocked"]
    assert len(await _audit(sessions, "reconcile.foreign_key_blocked")) == 1
    async with sessions() as s:
        assert len(list((await s.execute(select(OperatorAlert))).scalars())) == 1
    second = await _run(sync, sessions)
    assert second.foreign_keys == [] and second.foreign_teams == []


async def test_clean_state_changes_nothing(sync, people, fake_litellm, sessions):
    await _setup(sync, people, sessions)
    writes = len([c for c in fake_litellm.calls if c[0] == "POST"])
    report = await _run(sync, sessions)
    assert report.restored == [] and len([c for c in fake_litellm.calls if c[0] == "POST"]) == writes
    async with sessions() as s:
        assert await store.home_group(s, "ben") == "G1"


async def test_key_committed_while_the_list_is_fetched_is_not_revoked(sync, people, fake_litellm, sessions):
    """CI run 45291405304 (E3004) + review: a key row committed while reconcile fetches LiteLLM's key list (another
    api replica; its create transaction began a minute earlier, before LiteLLM issued the key) is missing from that
    list. Rows are read before the list, so such a key is not seen by this pass and is never revoked."""
    row = await _age(sessions, await _setup(sync, people, sessions))
    async with sessions() as s:
        (await s.get(ApiKey, row.id)).status = "revoked"  # not committed yet, as far as this pass can tell
        await s.commit()
    real = sync.ll.list_keys

    async def listed_before_the_key_existed():
        keys = [k for k in await real() if k.get("token") != row.token_hash]
        async with sessions() as s:  # the creating transaction commits now
            (await s.get(ApiKey, row.id)).status = "active"
            await s.commit()
        return keys

    sync.ll.list_keys = listed_before_the_key_existed
    await _run(sync, sessions)
    async with sessions() as s:
        assert (await s.get(ApiKey, row.id)).status == "active"
    assert await _audit(sessions, "reconcile.key_deleted") == []


async def test_key_suspended_while_the_list_is_fetched_stays_blocked(sync, people, fake_litellm, sessions):
    """Doubt review (cycle 2): a key suspended during the fetch (row `suspended` + LiteLLM block, committed) must not
    be unblocked by a pass deciding from a row read before the fetch: drift is judged on rows read after it."""
    row = await _age(sessions, await _setup(sync, people, sessions))
    real = sync.ll.list_keys

    async def suspended_during_the_fetch():
        async with sessions() as s:
            k = await s.get(ApiKey, row.id)
            await sync.ll.block_key(s, k.token_hash)
            k.status = "suspended"
            await s.commit()
        return await real()

    sync.ll.list_keys = suspended_during_the_fetch
    await _run(sync, sessions)
    assert fake_litellm.keys[row.token_hash].get("blocked") is True
    async with sessions() as s:
        assert (await s.get(ApiKey, row.id)).status == "suspended"
    assert await _audit(sessions, "reconcile.restore") == []


async def test_key_blocked_by_another_replica_before_its_commit_is_not_unblocked(sync, people, fake_litellm, sessions):
    """Doubt review (cycle 3): replica X suspends a key: LiteLLM block first, row commit after. This pass listed the
    key blocked and read the row still `active`; before flipping `blocked` it re-reads both, and X has committed."""
    row = await _age(sessions, await _setup(sync, people, sessions))
    real_list, real_info = sync.ll.list_keys, sync.ll.key_info

    async def x_blocked_in_litellm():
        async with sessions() as s:
            await sync.ll.block_key(s, row.token_hash)  # X: LiteLLM first ...
            await s.commit()
        return await real_list()

    async def x_committed_meanwhile(token):
        async with sessions() as s:  # ... X's row commit lands before the re-check
            (await s.get(ApiKey, row.id)).status = "suspended"
            await s.commit()
        return await real_info(token)

    sync.ll.list_keys, sync.ll.key_info = x_blocked_in_litellm, x_committed_meanwhile
    await _run(sync, sessions)
    assert fake_litellm.keys[row.token_hash].get("blocked") is True
    assert await _audit(sessions, "reconcile.restore") == []
