"""Background runner: due refreshes (80% when used, keep-alive when idle, also for a suspended owner), startup
recovery of a pending pair, expired-while-failing status, and the retry passes (6.3)."""

from datetime import UTC, datetime

from keyconnect_api.accounts import runner
from keyconnect_api.db.models import Account, AccountCredential, PendingRefresh, User
from keyconnect_plugin.ledger import keys

from .test_accounts_logins import connect


async def _claude(deps, fake, account="acct-1", user="ben"):
    _, done = await connect(deps, fake, user=user, account=account)
    return done.account_id


async def _use(deps, aid, who="priya"):
    await deps.redis.zadd(keys.active(account_id=str(aid)), {who: int(deps.now() * 1000)})


async def test_token_in_use_refreshes_at_80_percent_idle_one_does_not(deps, fake_oauth, clock):
    used = await _claude(deps, fake_oauth, "acct-1")
    idle = await _claude(deps, fake_oauth, "acct-2", user="priya")
    clock.advance(3600)
    await _use(deps, used)
    clock.advance(int(0.8 * 28800) - 3600 - 10)
    await runner.tick(deps)
    assert fake_oauth.count("refresh") == 0  # 10 s before 80%
    clock.advance(11)
    await runner.tick(deps)
    assert fake_oauth.count("refresh") == 1
    async with deps.sessions() as s:
        assert (await s.get(AccountCredential, used)).last_refresh_at.timestamp() == clock.t
        assert (await s.get(AccountCredential, idle)).last_refresh_at.timestamp() < clock.t - 3600
    await runner.tick(deps)
    assert fake_oauth.count("refresh") == 1  # not used since this refresh


async def test_idle_account_refreshes_at_keep_alive_also_for_an_owner_suspended_31_days(deps, fake_oauth, clock):
    """never-sign-users-out D7 (subscription-accounts "Accounts of a disabled owner"): keep-alive never stops, so a
    restored owner finds the login alive."""
    ben = await _claude(deps, fake_oauth, "acct-1")
    ana = await _claude(deps, fake_oauth, "acct-2", user="ana")
    async with deps.sessions() as s, s.begin():
        u = await s.get(User, "ana")
        u.status, u.suspended_at = "suspended", datetime.fromtimestamp(clock.t - 31 * 86400, UTC)
    clock.advance(24 * 86400 + 1)  # 80% of the 30-day refresh token lifetime
    await runner.tick(deps)
    async with deps.sessions() as s:
        assert (await s.get(AccountCredential, ben)).last_refresh_at.timestamp() == clock.t
        assert (await s.get(AccountCredential, ana)).last_refresh_at.timestamp() == clock.t


async def test_startup_adopts_pending_pair_without_provider_call(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    blob, kid = deps.ring.seal_json({"access": "sk-ant-oat01-new", "refresh": "r-new"})
    async with deps.sessions() as s, s.begin():
        s.add(PendingRefresh(account_id=aid, ciphertext=blob, key_id=kid))
    await runner.recover(deps)
    assert fake_oauth.count("refresh") == 0
    async with deps.sessions() as s:
        a, cred = await s.get(Account, aid), await s.get(AccountCredential, aid)
        assert a.status == "active" and await s.get(PendingRefresh, aid) is None
        assert deps.ring.open_json(cred.ciphertext, cred.key_id)["refresh"] == "r-new"


async def test_expired_while_failing_turns_refresh_failing_between_retries(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("refresh", (503, {"error": "temporarily_unavailable"}))
    clock.advance(60)
    await _use(deps, aid)
    clock.advance(int(0.8 * 28800))
    await runner.tick(deps)
    async with deps.sessions() as s:
        assert (await s.get(AccountCredential, aid)).refresh_failures == 1
        assert (await s.get(Account, aid)).status == "active"
    async with deps.sessions() as s, s.begin():  # next retry far away; the token expires before it
        (await s.get(AccountCredential, aid)).next_refresh_at = datetime.fromtimestamp(clock.t + 86400, UTC)
    clock.advance(0.2 * 28800)
    await runner.tick(deps)
    async with deps.sessions() as s:
        assert (await s.get(Account, aid)).status == "refresh_failing"


async def test_three_days_of_failed_refreshes_stay_refresh_failing_never_needs_login(deps, fake_oauth, clock):
    """never-sign-users-out (subscription-accounts "Long refresh failure never asks to sign in"): 503 for 3 days
    keeps "refresh failing", retried at least every 15 minutes; the first success makes it active again."""
    aid = await _claude(deps, fake_oauth)
    fake_oauth.script("refresh", *[(503, {"error": "temporarily_unavailable"})] * 400)
    clock.advance(60)
    await _use(deps, aid)
    clock.advance(int(0.8 * 28800))
    seen = set()
    for _ in range(3 * 24 * 4):
        await runner.tick(deps)
        async with deps.sessions() as s:
            seen.add((await s.get(Account, aid)).status)
        clock.advance(15 * 60)
    assert seen <= {"active", "refresh_failing"} and "refresh_failing" in seen
    assert fake_oauth.count("refresh") >= 3 * 24 * 4 - 8  # backoff caps at 15 min
    async with deps.sessions() as s:
        assert (await s.get(Account, aid)).status == "refresh_failing"
    fake_oauth.scripts["refresh"] = []
    await runner.tick(deps)
    async with deps.sessions() as s:
        assert (await s.get(Account, aid)).status == "active"


async def test_tick_polls_usage_of_shared_account_with_unknown_usage(deps, fake_oauth, clock):
    aid = await _claude(deps, fake_oauth)
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, aid)).sharing_enabled = True
    clock.advance(15 * 60)  # after the reading at connect, which this provider did not answer
    fake_oauth.calls.clear()
    fake_oauth.script("usage", (200, {"five_hour": {"utilization": 3, "resets_at": "2030-01-01T00:00:00Z"}}))
    await runner.tick(deps)
    assert fake_oauth.count("usage") == 1
    assert await deps.redis.hget(keys.window(account_id=str(aid), window="5h"), "source") == "endpoint"
