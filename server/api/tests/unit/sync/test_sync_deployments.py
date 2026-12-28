"""L1: reconcile of account deployments (litellm-admin): kc_* drift put back, admin disable / re-enable through
`kc_status`, admin delete vs. failed creation vs. mass disappearance, foreign deployments, `/model/info` down.
Fake LiteLLM (sync conftest), real Postgres; L2 halves run on the stack."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from keyconnect_api.accounts import crypto, definitions
from keyconnect_api.accounts import deployments as acc_dep
from keyconnect_api.db.models import Account, AccountCredential, AppEventRow, AuditEvent, OperatorAlert
from keyconnect_api.identity import tenancy
from keyconnect_api.litellm_admin import deployments as rec
from keyconnect_api.litellm_admin.client import LiteLLMError
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

EXP = datetime(2030, 1, 1, tzinfo=UTC)


@pytest.fixture
def ring() -> crypto.KeyRing:
    return crypto.KeyRing("k1", {"k1": crypto._parse(crypto.new_key_spec("k1"))[1]})


@pytest.fixture
def gone(monkeypatch):
    calls = []
    real = tenancy._frozen

    async def account_gone(session, account_id, reason):
        calls.append((account_id, reason))

    monkeypatch.setattr(tenancy, "_frozen", lambda m, n: account_gone if n == "account_gone" else real(m, n))
    return calls


@pytest.fixture
async def world(sync, people, sessions, ring, fake_litellm):
    await people.group("G1", "platform")
    for uid in ("ana", "ben"):
        await people.user(uid, "G1")

    async def connect(owner="ana", n=0, fail=False, provider="claude") -> uuid.UUID:
        """What a connect does: account row + credential + logged `/model/new` (`fail`: LiteLLM 500)."""
        aid = uuid.uuid4()
        d = definitions.shipped()[provider]
        async with sessions() as s:
            a = Account(
                id=aid,
                owner_id=owner,
                group_id="G1",
                provider_id=provider,
                provider_version=d.version,
                family=d.family,
                plan=d.plan,
                label="Claude Max",
                provider_account_id=f"{owner}-{aid.hex[:6]}",
                deployment_id=acc_dep.deployment_id(str(aid)),
                models=["claude-sonnet-4-5"],
                connected_at=EXP - timedelta(days=400, seconds=-n),
            )
            blob, kid = ring.seal_json({"access": f"tok-{aid.hex[:6]}", "refresh": "r"})
            cred = AccountCredential(account_id=aid, ciphertext=blob, key_id=kid, access_expires_at=EXP)
            s.add(a)
            await s.flush()
            s.add(cred)
            body = acc_dep.new_body(d, f"tok-{aid.hex[:6]}", rec.desired_info(a, cred))
            if fail:
                fake_litellm.fail["/model/new"] = 500
                with pytest.raises(LiteLLMError):
                    await acc_dep.create(s, sync.ll, a.deployment_id, body)
                del fake_litellm.fail["/model/new"]
            else:
                await acc_dep.create(s, sync.ll, a.deployment_id, body)
            await s.commit()
        return aid

    return connect


async def _run(sync, sessions, ring):
    async with sessions() as s:
        report = await rec.reconcile_deployments(s, sync.ll, ring)
        await s.commit()
        await tenancy.remirror(s, sync.redis)
    return report


async def _acc(sessions, aid) -> Account:
    async with sessions() as s:
        return await s.get(Account, aid)


async def _audits(sessions, action):
    async with sessions() as s:
        return [a for a in (await s.execute(select(AuditEvent))).scalars() if a.action == action]


async def _alerts(sessions):
    async with sessions() as s:
        return [a.incident for a in (await s.execute(select(OperatorAlert))).scalars()]


def _info(fake, aid):
    return fake.models[acc_dep.deployment_id(str(aid))]["model_info"]


async def test_connected_deployment_carries_all_kc_fields_and_reconcile_is_quiet(
    sync, sessions, ring, world, fake_litellm
):
    """X134 L1 half (5.76): one `anthropic/*`-style wildcard deployment with the 7 kc_* fields; no drift."""
    aid = await world()
    (dep,) = fake_litellm.models.values()
    assert dep["model_name"].endswith("/*")
    info = dep["model_info"]
    for f in ("kc_account", "kc_owner", "kc_group", "kc_plan", "kc_token_expires", "kc_status", "kc_models"):
        assert f in info
    assert info["kc_account"] == str(aid)
    report = await _run(sync, sessions, ring)
    assert report == rec.DeploymentReport()


async def test_edited_kc_owner_is_put_back_and_audited(sync, sessions, ring, world, fake_litellm):
    aid = await world()
    _info(fake_litellm, aid)["kc_owner"] = "mallory"
    report = await _run(sync, sessions, ring)
    assert report.restored == [str(aid)]
    assert _info(fake_litellm, aid)["kc_owner"] == "ana"
    (ev,) = await _audits(sessions, "deployment.restore")
    assert ev.before == {"kc_owner": "mallory"} and ev.after == {"kc_owner": "ana"}


@pytest.mark.parametrize("typed_paused_by", [False, True])
async def test_admin_pause_outside_the_write_log_is_an_admin_disable(
    sync, sessions, ring, world, fake_litellm, redis, typed_paused_by
):
    """X136 (a), (b) L1 half (5.78): admin_disabled, paused by admin, mirror paused; not restored next pass."""
    aid = await world()
    _info(fake_litellm, aid)["kc_status"] = "paused"
    if typed_paused_by:
        _info(fake_litellm, aid)["kc_paused_by"] = "keyconnect"
    report = await _run(sync, sessions, ring)
    assert report.admin_disabled == [str(aid)]
    a = await _acc(sessions, aid)
    assert (a.admin_disabled, a.status, a.paused_by) == (True, "paused", "admin")
    assert await redis.hget(keys.account(account_id=str(aid)), "status") == "paused"
    await _run(sync, sessions, ring)
    assert _info(fake_litellm, aid)["kc_status"] == "paused"  # reconcile never re-enables
    assert (await _acc(sessions, aid)).admin_disabled
    assert len(await _audits(sessions, "account.admin_disable")) == 1


async def test_keyconnect_logged_pause_is_not_an_admin_disable(sync, sessions, ring, world, fake_litellm):
    """X136 (c) L1 half (5.78): KeyConnect's own logged pause; the row was resumed since (write lost)."""
    aid = await world()
    async with sessions() as s:
        dep = acc_dep.deployment_id(str(aid))
        await acc_dep.update(
            s, sync.ll, dep, acc_dep.state_body(dep, {"kc_status": "paused", "kc_paused_by": "keyconnect"})
        )
        await s.commit()
    report = await _run(sync, sessions, ring)
    assert report.admin_disabled == []
    assert not (await _acc(sessions, aid)).admin_disabled
    assert _info(fake_litellm, aid)["kc_status"] == "active"  # put back to the row's state
    assert _info(fake_litellm, aid).get("kc_paused_by") is None


async def test_admin_reenable_clears_admin_disabled(sync, sessions, ring, world, fake_litellm):
    aid = await world()
    _info(fake_litellm, aid)["kc_status"] = "paused"
    await _run(sync, sessions, ring)
    _info(fake_litellm, aid)["kc_status"] = "active"
    report = await _run(sync, sessions, ring)
    assert report.admin_enabled == [str(aid)]
    a = await _acc(sessions, aid)
    assert (a.admin_disabled, a.status, a.paused_by) == (False, "active", None)


async def test_own_pause_from_tenancy_is_written_with_paused_by(sync, sessions, ring, world, fake_litellm):
    """KeyConnect's own pause (user left every group): kc_status paused + kc_paused_by keyconnect, no admin flag."""
    aid = await world()
    async with sessions() as s:
        await tenancy.pause_owned(s, "ana")
        await s.commit()
    await _run(sync, sessions, ring)
    assert _info(fake_litellm, aid)["kc_status"] == "paused"
    assert _info(fake_litellm, aid)["kc_paused_by"] == "keyconnect"
    assert not (await _acc(sessions, aid)).admin_disabled
    await _run(sync, sessions, ring)  # stays own
    assert not (await _acc(sessions, aid)).admin_disabled


async def test_pause_batch_is_one_owner_notification_and_per_account_state_events(sessions, world):
    """E316 (5.31) L1: Ana's 2 accounts paused -> 2 `account.changed` state events, 1 `accounts.paused`."""
    ids = {await world(n=0), await world(n=1)}
    async with sessions() as s:
        assert await tenancy.pause_owned(s, "ana") == 2
        assert await tenancy.pause_owned(s, "ana") == 0  # same batch: nothing new, no second notification
        await s.commit()
    async with sessions() as s:
        q = select(AppEventRow).where(AppEventRow.user_id == "ana", AppEventRow.type.like("account%"))
        rows = list((await s.execute(q)).scalars())
    assert sorted(r.type for r in rows) == ["account.changed", "account.changed", "accounts.paused"]
    note = next(r for r in rows if r.type == "accounts.paused")
    assert set(note.payload["account_ids"]) == {str(i) for i in ids} and note.payload["text"]


async def test_two_of_ten_vanish_are_recreated_paused_by_an_admin_and_failed_creation_is_retried(
    sync, sessions, ring, world, fake_litellm, redis, gone
):
    """X137 L1 half (5.79), never-sign-users-out D7: (a) 2 of 10 (20 %) missing after an ok write -> recreated and
    paused by an admin, never removed: login kept, gifts not ended, no alert; (b) /model/new 500 -> recreated."""
    ids = [await world(n=i) for i in range(10)]
    failed = await world(n=10, fail=True)
    for aid in ids[:2]:
        del fake_litellm.models[acc_dep.deployment_id(str(aid))]
    report = await _run(sync, sessions, ring)
    assert sorted(report.paused) == sorted(str(a) for a in ids[:2])
    assert sorted(report.recreated) == sorted([str(failed), *(str(a) for a in ids[:2])])
    assert acc_dep.deployment_id(str(failed)) in fake_litellm.models
    for aid in ids[:2]:
        a = await _acc(sessions, aid)
        assert (a.status, a.admin_disabled, a.paused_by, a.admin_removed) == ("paused", True, "admin", False)
        assert await redis.hget(keys.account(account_id=str(aid)), "status") == "paused"
        assert _info(fake_litellm, aid)["kc_status"] == "paused"
        async with sessions() as s:
            assert await s.get(AccountCredential, aid) is not None  # the login stays
    assert gone == []
    assert len(await _audits(sessions, "account.admin_delete_paused")) == 2
    assert await _alerts(sessions) == []
    # later passes keep them paused (never re-enabled, never removed)
    await _run(sync, sessions, ring)
    for aid in ids[:2]:
        a = await _acc(sessions, aid)
        assert (a.status, a.admin_disabled) == ("paused", True)
        assert _info(fake_litellm, aid)["kc_status"] == "paused"


async def test_three_of_ten_vanish_are_recreated_with_an_alert(sync, sessions, ring, world, fake_litellm, gone):
    ids = [await world(n=i) for i in range(10)]
    for aid in ids[:3]:
        del fake_litellm.models[acc_dep.deployment_id(str(aid))]
    report = await _run(sync, sessions, ring)
    assert report.paused == [] and gone == []
    assert sorted(report.recreated) == sorted(str(a) for a in ids[:3])
    assert await _alerts(sessions) == ["deployments_vanished"]
    body = fake_litellm.models[acc_dep.deployment_id(str(ids[0]))]
    assert body["litellm_params"]["api_key"] == f"tok-{ids[0].hex[:6]}"


@pytest.mark.parametrize(("have", "lost", "restore"), [(1, 1, False), (4, 1, False), (4, 2, True)])
async def test_small_install_one_missing_is_an_admin_delete(
    sync, sessions, ring, world, fake_litellm, have, lost, restore
):
    """One missing deployment is over 20 % on an install with fewer than 5 accounts, and still an admin delete
    (paused, no alert); a restore needs at least 2 missing."""
    ids = [await world(n=i) for i in range(have)]
    for aid in ids[:lost]:
        del fake_litellm.models[acc_dep.deployment_id(str(aid))]
    report = await _run(sync, sessions, ring)
    assert sorted(report.recreated) == sorted(str(a) for a in ids[:lost])
    assert report.paused == ([] if restore else [str(ids[0])])
    assert (await _acc(sessions, ids[0])).status == ("active" if restore else "paused")
    assert await _alerts(sessions) == (["deployments_vanished"] if restore else [])


async def test_model_info_down_changes_nothing(sync, sessions, ring, world, fake_litellm, gone):
    """X138 L1 half (5.80): `/model/info` 500 -> the pass raises before any change; Sync logs it."""
    ids = [await world(n=i) for i in range(3)]
    fake_litellm.models.clear()
    fake_litellm.fail["/v2/model/info"] = 500
    await sync.reconcile()  # logs, does not raise
    for aid in ids:
        assert not (await _acc(sessions, aid)).admin_removed
    assert len(fake_litellm.writes("/model/new")) == 3  # only the 3 connects, nothing recreated
    assert gone == []


async def test_foreign_deployment_is_disabled_once_with_audit_and_alert(sync, sessions, ring, world, fake_litellm):
    """X140 L1 half (5.82)."""
    await world()
    fake_litellm.models["admin-made"] = {
        "model_name": "anthropic/*",
        "litellm_params": {"model": "anthropic/*", "api_key": "x"},
        "model_info": {"id": "admin-made", "db_model": True},
    }
    fake_litellm.models["from-config"] = {"model_name": "x", "litellm_params": {}, "model_info": {"id": "from-config"}}
    report = await _run(sync, sessions, ring)
    assert report.foreign == ["admin-made"]
    assert fake_litellm.models["admin-made"]["model_info"]["kc_status"] == "disabled"
    assert "kc_status" not in fake_litellm.models["from-config"]["model_info"]
    assert len(await _audits(sessions, "deployment.foreign_disable")) == 1
    assert await _alerts(sessions) == ["foreign_deployment:admin-made"]
    assert (await _run(sync, sessions, ring)).foreign == []


async def test_reconcile_skips_an_account_another_transaction_holds(sync, sessions, ring, world, fake_litellm):
    """X216 root cause (CI run 45191315799): reconcile locked every account and deadlocked with a Yes racing a
    disconnect. An account held by a request is skipped (next pass) without waiting, and its deployment is
    neither foreign nor missing; the other accounts are still reconciled."""
    held, other = await world(n=0), await world(n=1)
    del fake_litellm.models[acc_dep.deployment_id(str(held))]  # would count as vanished if it were not skipped
    _info(fake_litellm, other)["kc_owner"] = "mallory"
    async with sessions() as lock, lock.begin():
        await lock.execute(select(Account).where(Account.id == held).with_for_update())
        report = await asyncio.wait_for(_run(sync, sessions, ring), timeout=10)
    assert report.restored == [str(other)]
    assert report.paused == [] and report.recreated == [] and report.foreign == []
    assert (await _acc(sessions, held)).status == "active"


async def test_account_committed_while_the_list_is_fetched_is_not_removed(sync, sessions, ring, world, fake_litellm):
    """Review of 3fd08ec: a connect commits its account row (deployment already in LiteLLM) while reconcile fetches
    LiteLLM's deployment list, taken before the deployment existed. Rows are read before the list, so the new
    account is not seen by this pass: never 'deleted by an admin', never admin_removed."""
    aid = await world()
    dep_id = acc_dep.deployment_id(str(aid))
    async with sessions() as s:
        (await s.get(Account, aid)).status = "disconnected"  # stands for "not committed yet"
        await s.commit()
    real = sync.ll.list_models

    async def listed_before_the_deployment_existed():
        deps = [d for d in await real() if str((d.get("model_info") or {}).get("id")) != dep_id]
        async with sessions() as s:  # the connect transaction commits now
            (await s.get(Account, aid)).status = "active"
            await s.commit()
        return deps

    sync.ll.list_models = listed_before_the_deployment_existed
    report = await _run(sync, sessions, ring)
    assert report.paused == [] and report.recreated == []
    a = await _acc(sessions, aid)
    assert a.status == "active" and a.admin_removed is False


# ------------------------------------------------------------------ route settings (design D28, litellm-admin
# "Route settings written into account deployments")
async def _route(sessions, ring, provider, **entry):
    from keyconnect_api.accounts import route_settings as rs

    headers = entry.pop("headers", {})
    async with sessions() as s:
        await rs.store(s, rs.ROUTE_KEY, {provider: {**entry, **rs.seal_headers(headers, ring)}})
        await s.commit()


def _params(fake, aid):
    return fake.models[acc_dep.deployment_id(str(aid))]["litellm_params"]


async def test_hand_edited_timeout_is_put_back_to_the_route_value(sync, sessions, ring, world, fake_litellm):
    """Scenario "Hand edit on LiteLLM's model page reverted"."""
    aid = await world(provider="deepseek")
    await _route(sessions, ring, "deepseek", timeout=300)
    _params(fake_litellm, aid)["timeout"] = 5
    await _run(sync, sessions, ring)
    assert _params(fake_litellm, aid)["timeout"] == 300
    (ev,) = await _audits(sessions, "deployment.restore_params")
    assert ev.source == "reconcile" and ev.before == {"timeout": 5} and ev.after == {"timeout": 300}
    await _run(sync, sessions, ring)  # quiet afterwards
    assert len(await _audits(sessions, "deployment.restore_params")) == 1


async def test_hand_added_timeout_without_route_settings_goes_back_to_the_gateway_value(
    sync, sessions, ring, world, fake_litellm
):
    aid = await world()
    _params(fake_litellm, aid)["stream_timeout"] = 2
    await _run(sync, sessions, ring)
    assert _params(fake_litellm, aid)["stream_timeout"] == 120
    await _run(sync, sessions, ring)
    assert len(await _audits(sessions, "deployment.restore_params")) == 1


async def test_hand_added_header_removed_and_route_header_kept_secret(sync, sessions, ring, world, fake_litellm):
    """Scenario "Hand-added header removed": `extra_headers` written whole; the audit holds names, never values."""
    aid = await world(provider="deepseek")
    await _route(sessions, ring, "deepseek", headers={"X-Egress-Token": "egress-91aa"})
    _params(fake_litellm, aid)["extra_headers"] = {"X-Debug": "1"}
    await _run(sync, sessions, ring)
    assert _params(fake_litellm, aid)["extra_headers"] == {"X-Egress-Token": "egress-91aa"}
    (ev,) = await _audits(sessions, "deployment.restore_params")
    assert ev.before == {"headers": ["X-Debug"]} and ev.after == {"headers": ["X-Egress-Token"]}
    assert "egress-91aa" not in repr((ev.before, ev.after))


async def test_masked_header_value_is_not_drift(sync, sessions, ring, world, fake_litellm):
    """`/model/info` masks values whose names look secret: a masked value with the right name is no drift."""
    aid = await world(provider="deepseek")
    await _route(sessions, ring, "deepseek", headers={"X-Egress-Token": "egress-91aa"})
    _params(fake_litellm, aid)["extra_headers"] = {"X-Egress-Token": "eg****aa"}
    await _run(sync, sessions, ring)
    assert await _audits(sessions, "deployment.restore_params") == []


async def test_recreated_deployment_carries_the_route_settings(sync, sessions, ring, world, fake_litellm):
    aid = await world(provider="deepseek", fail=True)
    await _route(sessions, ring, "deepseek", timeout=300, stream_timeout=60, headers={"X-Cost-Center": "plat-ai"})
    report = await _run(sync, sessions, ring)
    assert report.recreated == [str(aid)]
    p = _params(fake_litellm, aid)
    assert (p["timeout"], p["stream_timeout"], p["extra_headers"]) == (300, 60, {"X-Cost-Center": "plat-ai"})


async def test_copilot_definition_headers_are_part_of_the_desired_state(sync, sessions, ring, world, fake_litellm):
    """The route's own headers (Copilot) stay in `extra_headers`; removing one by hand is drift."""
    d = definitions.shipped()["copilot"]
    assert d.deployment.extra_headers
    aid = await world(provider="copilot")
    _params(fake_litellm, aid)["extra_headers"] = {}
    await _run(sync, sessions, ring)
    assert _params(fake_litellm, aid)["extra_headers"] == d.deployment.extra_headers
