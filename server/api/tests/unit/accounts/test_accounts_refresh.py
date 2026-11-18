"""Refresh: single flight, pending pair, error classes, deployment write, notifications (tasks 6.19, 6.20,
6.21-6.23 (state), 6.25, 6.31-6.33, 6.39, 6.47, 6.48, 6.56)."""

import asyncio

import pytest
from keyconnect_api.accounts import definitions, logins, refresh
from keyconnect_api.db.models import Account, AccountCredential, PendingRefresh, ProviderDefinition, User
from keyconnect_api.identity import tenancy

from .test_accounts_logins import connect


@pytest.fixture
def notices(monkeypatch):
    sent: list[tuple[str, str]] = []

    async def fake_notify(session, user_id, type_, payload, dedupe_key=None):
        sent.append((user_id, str(type_)))

    monkeypatch.setattr(tenancy, "notify", fake_notify)
    return sent


async def _claude(deps, fake, account="acct-1"):
    _, done = await connect(deps, fake, account=account)
    return done.account_id


async def _row(deps, aid):
    async with deps.sessions() as s:
        return await s.get(Account, aid), await s.get(AccountCredential, aid)


async def test_6_32_refresh_writes_only_api_key_and_expiry(deps, fake_oauth, fake_litellm, clock):
    aid = await _claude(deps, fake_oauth)
    before = {k: dict(v) if isinstance(v, dict) else v for k, v in fake_litellm.deployments[f"kc-acct-{aid}"].items()}
    clock.advance(7 * 3600)
    assert await refresh.refresh_account(deps, aid) == "refreshed"
    upd = [b for p, b in fake_litellm.calls if p == "/model/update"]
    assert len(upd) == 1
    assert set(upd[0]["litellm_params"]) == {"api_key"} and set(upd[0]["model_info"]) == {"id", "kc_token_expires"}
    after = fake_litellm.deployments[f"kc-acct-{aid}"]
    assert after["litellm_params"]["api_key"] != before["litellm_params"]["api_key"]
    assert {k: v for k, v in after["model_info"].items() if k != "kc_token_expires"} == {
        k: v for k, v in before["model_info"].items() if k != "kc_token_expires"
    }
    h = await deps.redis.hgetall(f"kc:acct:{aid}")
    assert int(h["token_expires_ms"]) == int((clock.t + 8 * 3600) * 1000)


async def test_6_19_single_flight_waiter_rereads(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    clock.advance(1)
    fake_oauth.delay_s["refresh"] = 0.5
    t = deps.now()
    res = await asyncio.gather(refresh.refresh_account(deps, aid, t), refresh.refresh_account(deps, aid, t))
    assert sorted(res) == ["fresh", "refreshed"] and fake_oauth.count("refresh") == 1


async def test_6_19_waiter_dropped_after_lock_timeout(deps, fake_oauth, monkeypatch, clock):
    aid = await _claude(deps, fake_oauth)
    clock.advance(1)
    monkeypatch.setattr(refresh, "LOCK_TIMEOUT_S", 1)  # scaled 10 s -> 1 s
    fake_oauth.delay_s["refresh"] = 1.3
    t = deps.now()
    res = await asyncio.gather(refresh.refresh_account(deps, aid, t), refresh.refresh_account(deps, aid, t))
    assert sorted(res) == ["dropped", "refreshed"] and fake_oauth.count("refresh") == 1


async def test_6_39_burst_20_accounts_10_workers(deps, fake_oauth, clock):
    ids = [await _claude(deps, fake_oauth, f"acct-{i}") for i in range(20)]
    clock.advance(1)
    t = deps.now()

    async def worker():
        return [await refresh.refresh_account(deps, a, t) for a in ids]

    res = [r for rs in await asyncio.gather(*(worker() for _ in range(10))) for r in rs]
    assert fake_oauth.count("refresh") == 20 and res.count("refreshed") == 20


async def test_6_20_and_6_47_pending_pair_recovered_first(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    _, cred = await _row(deps, aid)
    old = deps.ring.open_json(cred.ciphertext, cred.key_id)
    rotated = await deps.provider.refresh(definitions.shipped()["claude"], old["refresh"])  # provider rotated...
    await refresh._write_pending(deps, aid, {"access": rotated.access, "refresh": rotated.refresh})  # ...then crash
    calls = fake_oauth.count("refresh")
    assert await refresh.refresh_account(deps, aid) == "recovered"
    assert fake_oauth.count("refresh") == calls  # no provider call during recovery
    a, cred = await _row(deps, aid)
    assert a.status == "active" and deps.ring.open_json(cred.ciphertext, cred.key_id)["refresh"] == rotated.refresh
    async with deps.sessions() as s:
        assert await s.get(PendingRefresh, aid) is None
    clock.advance(7 * 3600)
    assert await refresh.refresh_account(deps, aid) == "refreshed"  # the adopted pair works; old one is revoked


async def test_6_48_reset_429_retry_invalid_grant_needs_login(deps, fake_oauth, clock, notices):
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("refresh", (503, {}), (429, {}))
    for _ in range(2):
        assert await refresh.refresh_account(deps, aid) == "retry"
        a, cred = await _row(deps, aid)
        assert a.status == "active"
    assert cred.next_refresh_at.timestamp() == clock.t + 60
    fake_oauth.script("refresh", (400, {"error": "invalid_grant"}))
    assert await refresh.refresh_account(deps, aid) == "needs_login"
    a, cred = await _row(deps, aid)
    assert a.status == "needs_login" and cred.next_refresh_at is None
    assert await refresh.refresh_account(deps, aid) == "skipped"  # 0 further retries
    assert ("ben", "login.needed") in notices
    assert (await deps.redis.hgetall(f"kc:acct:{aid}"))["status"] == "needs_login"


async def test_6_56_invalid_client_retries_and_alerts(deps, fake_oauth):
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("refresh", (401, {"error": "invalid_client"}), (400, {"error": "unauthorized_client"}))
    assert await refresh.refresh_account(deps, aid) == "retry"
    assert await refresh.refresh_account(deps, aid) == "retry"
    assert deps.alerts == ["invalid_client:claude"]
    a, _ = await _row(deps, aid)
    assert a.status == "active"


async def _copilot(deps, fake):
    st = await logins.start(deps, "ben", "g-platform", "copilot")
    fake.device_approve(st.user_code, "gh-1")
    await logins.poll_once(deps, st.login_id)
    return (await logins.status(deps, "ben", st.login_id)).account_id


async def test_6_31_copilot_exchange_keeps_github_token(deps, fake_oauth, fake_litellm):
    aid = await _copilot(deps, fake_oauth)
    _, before = await _row(deps, aid)
    assert await refresh.refresh_account(deps, aid) == "refreshed"
    _, after = await _row(deps, aid)
    assert after.ciphertext == before.ciphertext and fake_oauth.count("exchange") == 2
    key = fake_litellm.deployments[f"kc-acct-{aid}"]["litellm_params"]["api_key"]
    assert key.startswith("tid=") and key in fake_oauth.access_tokens


async def test_6_56_github_401_on_exchange_needs_login(deps, fake_oauth):
    aid = await _copilot(deps, fake_oauth)
    fake_oauth.script("exchange", (401, {"message": "Bad credentials"}))
    assert await refresh.refresh_account(deps, aid) == "needs_login"


async def test_6_33_definition_change_needs_no_app_change(deps, fake_oauth):
    aid = await _claude(deps, fake_oauth)
    d = definitions.shipped()["claude"]
    raw = d.model_dump(by_alias=True)
    raw["version"], raw["oauth"]["tokenUrl"] = 2, "https://platform.claude.com/v2/token"
    async with deps.sessions() as s, s.begin():
        s.add(ProviderDefinition(id="claude", version=2, family="anthropic", definition=raw))
    assert await refresh.refresh_account(deps, aid) == "refreshed"
    await connect(deps, fake_oauth, account="acct-new")
    paths = [c["path"] for c in fake_oauth.calls if c["kind"] in ("code", "refresh")]
    assert paths[-2:] == ["/v2/token", "/v2/token"]


async def test_6_22_failing_on_expiry_and_recovery(deps, fake_oauth, clock, notices):
    aid = await _claude(deps, fake_oauth)
    async with deps.sessions() as s, s.begin():
        (await s.get(AccountCredential, aid)).access_expires_at = refresh._dt(clock.t + 60)
    fake_oauth.script("refresh", (503, {}), (503, {}))
    await refresh.refresh_account(deps, aid)
    clock.advance(30)
    await refresh.refresh_account(deps, aid)
    assert (await _row(deps, aid))[0].status == "active"
    clock.advance(30)  # token expired while failing
    async with deps.sessions() as s, s.begin():
        a, c = await s.get(Account, aid), await s.get(AccountCredential, aid)
        await refresh.evaluate_failing(deps, s, a, c, clock.t)
    assert (await _row(deps, aid))[0].status == "refresh_failing"
    h = await deps.redis.hgetall(f"kc:acct:{aid}")
    assert h["refresh_failures"] == "2" and int(h["refresh_first_fail_ms"]) > 0
    clock.advance(30)
    assert await refresh.refresh_account(deps, aid) == "refreshed"
    assert (await _row(deps, aid))[0].status == "active"
    assert (await deps.redis.hgetall(f"kc:acct:{aid}"))["refresh_failures"] == "0"


async def test_6_25_refresh_failing_notices_follow_setting(deps, fake_oauth, clock, notices):
    aid = await _claude(deps, fake_oauth)

    async def cycle():
        fake_oauth.script("refresh", *[(503, {})] * 3)
        for gap in (0, 300, 600):
            clock.advance(gap)
            await refresh.refresh_account(deps, aid)
        assert (await _row(deps, aid))[0].status == "refresh_failing"
        assert await refresh.refresh_account(deps, aid) == "refreshed"

    await cycle()
    await cycle()
    assert [t for _, t in notices].count("login.refresh_failing") == 2
    async with deps.sessions() as s, s.begin():
        (await s.get(User, "ben")).notification_prefs = {"login_expiry": False}
    notices.clear()
    await cycle()
    fake_oauth.script("refresh", (400, {"error": "invalid_grant"}))
    await refresh.refresh_account(deps, aid)
    assert not [t for _, t in notices if t.startswith("login.")]
    assert (await _row(deps, aid))[0].status == "needs_login"  # the row still shows "Sign in again"


async def test_6_57_failed_deployment_write_keeps_old_expiry_in_gateway(deps, fake_oauth, fake_litellm, clock):
    aid = await _claude(deps, fake_oauth)
    old_ms = (await deps.redis.hgetall(f"kc:acct:{aid}"))["token_expires_ms"]
    fake_litellm.fail["/model/update"] = [500]
    clock.advance(7 * 3600)
    await refresh.refresh_account(deps, aid)
    _, cred = await _row(deps, aid)
    assert cred.deployment_synced is False
    assert (await deps.redis.hgetall(f"kc:acct:{aid}"))["token_expires_ms"] == old_ms


async def test_6_57_unsynced_write_retried_with_backoff_then_failing_at_old_expiry(
    deps, fake_oauth, fake_litellm, clock, notices
):
    fake_oauth.expires_in = 3000  # 50 min tokens: the refresh at 80% leaves the old one 10 min
    aid = await _claude(deps, fake_oauth)
    old_ms = int((await deps.redis.hgetall(f"kc:acct:{aid}"))["token_expires_ms"])
    fake_litellm.fail["/model/update"] = [500] * 5
    clock.advance(2400)
    t0 = clock.t

    def pushes() -> int:
        return sum(1 for p, b in fake_litellm.calls if p == "/model/update" and "api_key" in b["litellm_params"])

    await refresh.refresh_account(deps, aid)
    h = await deps.redis.hgetall(f"kc:acct:{aid}")
    assert h["refresh_failures"] == "1" and int(h["token_expires_ms"]) == old_ms and h["status"] == "active"
    attempts = []
    for _ in range(25 * 60):
        clock.advance(1)
        n = pushes()
        await refresh.push_unsynced_due(deps)
        if clock.t - t0 == 601:
            assert (await _row(deps, aid))[0].status == "refresh_failing"  # old token expired at +600
        if pushes() > n:
            attempts.append(round(clock.t - t0))
    # retries 30 s, 60 s, doubling: +30, +90, +210, +450, +930 (old token expires at +600)
    assert attempts[:5] == [30, 90, 210, 450, 930]
    a, cred = await _row(deps, aid)
    assert a.status == "active" and cred.deployment_synced and cred.refresh_failures == 0
    upd = [b for p, b in fake_litellm.calls if p == "/model/update" and b["litellm_params"]][-1]
    assert set(upd["litellm_params"]) == {"api_key"} and upd["model_info"]["kc_token_expires"] > old_ms
    assert int((await deps.redis.hgetall(f"kc:acct:{aid}"))["token_expires_ms"]) > old_ms


async def test_6_57_status_failing_once_old_token_expired(deps, fake_oauth, fake_litellm, clock, notices):
    fake_oauth.expires_in = 3000
    aid = await _claude(deps, fake_oauth)
    fake_litellm.fail["/model/update"] = [500] * 20
    clock.advance(2400)
    await refresh.refresh_account(deps, aid)
    clock.advance(500)  # old token still valid at +500 s
    await refresh.push_unsynced_due(deps)
    assert (await _row(deps, aid))[0].status == "active"
    clock.advance(500)  # +1000 s: old token expired at +600 s
    await refresh.push_unsynced_due(deps)
    assert (await _row(deps, aid))[0].status == "refresh_failing"
    assert (await deps.redis.hgetall(f"kc:acct:{aid}"))["status"] == "refresh_failing"


async def test_6_41_group_members_hear_needs_login_and_its_end(deps, fake_oauth, notices):
    # F205 server half: Priya (same group) gets `account.changed` when Kenji's (here Ben's) account needs a login
    # and again when he signs in again, so her view converges without a reload; Ana (other group) gets nothing
    aid = await _claude(deps, fake_oauth)
    notices.clear()
    fake_oauth.script("refresh", (400, {"error": "invalid_grant"}))
    assert await refresh.refresh_account(deps, aid) == "needs_login"
    assert ("priya", "account.changed") in notices and ("ben", "account.changed") in notices
    assert not [u for u, _ in notices if u == "ana"]
    notices.clear()
    st = await logins.start(deps, "ben", "g-platform", "claude", account_id=aid)  # "Sign in again"
    await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url, "acct-1"))
    assert (await _row(deps, aid))[0].status == "active"
    assert ("priya", "account.changed") in notices and not [u for u, _ in notices if u == "ana"]
