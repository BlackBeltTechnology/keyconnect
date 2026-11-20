"""Server-run logins, pending limits, duplicates, API-key accounts (tasks 6.5-6.10, 6.12, 6.14, 6.15, 6.35,
6.44, 6.45, 6.52-6.55, 7.40)."""

import asyncio
from decimal import Decimal

import pytest
from keyconnect_api.accounts import logins
from keyconnect_api.db.models import Account, AccountCredential, AuditEvent, GroupSharingRules, PendingLogin
from keyconnect_api.errors import KeyConnectError
from sqlalchemy import func, select


async def _count(deps, model, *where) -> int:
    async with deps.sessions() as s:
        return int((await s.execute(select(func.count()).select_from(model).where(*where))).scalar_one())


async def connect(deps, fake, user="ben", provider="claude", account="acct-1", group="g-platform"):
    st = await logins.start(deps, user, group, provider)
    return st, await logins.finish_redirect(deps, user, st.login_id, fake.approve(st.authorize_url, account))


async def test_6_5_closed_list(deps):
    with pytest.raises(KeyConnectError) as e:
        await logins.start(deps, "ben", "g-platform", "qwen")
    assert 400 <= e.value.status < 500
    assert await _count(deps, PendingLogin) == 0 and await _count(deps, Account) == 0
    with pytest.raises(KeyConnectError):  # Z.ai GLM is a key paste (parent decision), not a login
        await logins.start(deps, "ben", "g-platform", "zai_glm")
    a = await logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": "zai-key-1"}, None, None)
    assert a.plan == "subscription_window"


async def test_6_6_state_ttl_10_minutes(deps, fake_oauth, clock):
    st = await logins.start(deps, "ben", "g-platform", "claude")
    clock.advance(9 * 60 + 59)
    done = await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url))
    assert done.status == "done" and fake_oauth.count("code") == 1
    st2 = await logins.start(deps, "ben", "g-platform", "claude")
    clock.advance(10 * 60 + 1)
    late = await logins.finish_redirect(deps, "ben", st2.login_id, fake_oauth.approve(st2.authorize_url, "acct-2"))
    assert late.status == "expired" and fake_oauth.count("code") == 1


async def test_6_7_and_6_53_three_pending(deps, fake_oauth, clock):
    await logins.start(deps, "ben", "g-platform", "claude")
    await logins.start(deps, "ben", "g-platform", "chatgpt")
    await logins.start(deps, "ben", "g-platform", "copilot")  # device code counts (6.53)
    with pytest.raises(KeyConnectError) as e:
        await logins.start(deps, "ben", "g-platform", "gemini")
    assert e.value.status == 409
    clock.advance(10 * 60 + 1)  # the two browser logins expired; device code (900 s) still pending
    await logins.start(deps, "ben", "g-platform", "gemini")


async def test_6_8_pkce_verifier_stays_on_server(deps, fake_oauth):
    st, done = await connect(deps, fake_oauth)
    assert "code_challenge_method=S256" in st.authorize_url
    verifier = next(c for c in fake_oauth.calls if c["kind"] == "code")["body"]["code_verifier"]
    assert verifier not in repr(st) and verifier not in repr(done)


async def test_6_9_reopen_same_url_ttl_from_start(deps, fake_oauth, clock):
    st = await logins.start(deps, "ben", "g-platform", "claude")
    clock.advance(9 * 60)
    again = await logins.status(deps, "ben", st.login_id)
    assert again.authorize_url == st.authorize_url
    clock.advance(90)
    late = await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url))
    assert late.status == "expired" and await _count(deps, Account) == 0


async def test_6_10_loopback_checks_before_exchange(deps, fake_oauth):
    st = await logins.start(deps, "ben", "g-platform", "chatgpt")
    good = fake_oauth.approve(st.authorize_url)
    query = good.split("?", 1)[1]
    for bad in (
        f"http://127.0.0.2:1455/auth/callback?{query}",
        f"http://localhost:1456/auth/callback?{query}",
        f"http://localhost:1455@evil.example/auth/callback?{query}",
        f"http://localhost:1455/auth/callback/?{query}",
    ):
        with pytest.raises(KeyConnectError):
            await logins.finish_redirect(deps, "ben", st.login_id, bad)
    assert fake_oauth.count("code") == 0
    assert (await logins.status(deps, "ben", st.login_id)).status == "pending"
    done = await logins.finish_redirect(deps, "ben", st.login_id, f"http://127.0.0.1:1455/auth/callback?{query}")
    assert done.status == "done" and fake_oauth.count("code") == 1


async def test_other_users_state_rejected(deps, fake_oauth):
    st = await logins.start(deps, "ben", "g-platform", "claude")
    with pytest.raises(KeyConnectError) as e:
        await logins.finish_redirect(deps, "priya", st.login_id, fake_oauth.approve(st.authorize_url))
    assert e.value.status == 404
    assert (await logins.status(deps, "ben", st.login_id)).status == "pending"


async def test_6_12_duplicate_generic_and_audited(deps, fake_oauth):
    await connect(deps, fake_oauth, "ben", account="acct-1")
    _, dup = await connect(deps, fake_oauth, "priya", account="acct-1")  # the owner's own: test_accounts_naming
    assert dup.status == "failed" and dup.message == "This account can't be connected here"
    assert await _count(deps, Account) == 1
    assert await _count(deps, AuditEvent, AuditEvent.action == "account.duplicate") == 1


async def test_pasted_key_duplicate_is_generic_audited_and_rate_limited(deps):
    """Security review 14.2 L5 (D6): the API-key path answers duplicates like the OAuth path: generic 409,
    audited, the 6th within an hour 429."""
    await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-dup"}, 50, None)
    for _ in range(5):
        with pytest.raises(KeyConnectError) as e:
            await logins.connect_api_key(deps, "priya", "g-platform", "deepseek", {"api_key": "sk-ds-dup"}, 50, None)
        assert e.value.status == 409 and e.value.message == "This account can't be connected here"
    with pytest.raises(KeyConnectError) as e:
        await logins.connect_api_key(deps, "priya", "g-platform", "deepseek", {"api_key": "sk-ds-dup"}, 50, None)
    assert e.value.status == 429 and int(e.value.headers["Retry-After"]) > 0
    assert await _count(deps, AuditEvent, AuditEvent.action == "account.duplicate") == 6
    assert await _count(deps, Account) == 1


async def _admin_removed(deps, aid):
    """What the deployment reconcile does when an admin deleted the deployment (litellm_admin.deployments)."""
    async with deps.sessions() as s, s.begin():
        a = await s.get(Account, aid)
        a.status, a.admin_removed = "removed", True


async def test_reconnect_after_admin_removal_is_a_new_start(deps, fake_oauth):
    """G26 / 6.38 logic: the same provider account reconnects as a new account (no gifts carried over)."""
    _, first = await connect(deps, fake_oauth, "ben", account="acct-1")
    await _admin_removed(deps, first.account_id)
    _, again = await connect(deps, fake_oauth, "ben", account="acct-1")
    assert again.status == "done" and again.account_id != first.account_id
    async with deps.sessions() as s:
        old, new = await s.get(Account, first.account_id), await s.get(Account, again.account_id)
        assert (old.status, new.status) == ("disconnected", "active")
        assert await s.get(AccountCredential, first.account_id) is None
    assert await _count(deps, AuditEvent, AuditEvent.action == "account.duplicate") == 0


async def test_someone_elses_removed_account_stays_taken(deps, fake_oauth):
    _, first = await connect(deps, fake_oauth, "ben", account="acct-1")
    await _admin_removed(deps, first.account_id)
    _, dup = await connect(deps, fake_oauth, "priya", account="acct-1")
    assert dup.message == "This account can't be connected here"


async def test_relogin_different_account_refused(deps, fake_oauth):
    _, done = await connect(deps, fake_oauth, "ben", account="acct-1")
    st = await logins.start(deps, "ben", "g-platform", "claude", account_id=done.account_id)
    res = await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url, "acct-other"))
    assert res.message == "This is a different account; connect it as a new account"


async def test_6_44_parallel_replay_one_exchange(deps, fake_oauth):
    st = await logins.start(deps, "ben", "g-platform", "claude")
    url = fake_oauth.approve(st.authorize_url)
    res = await asyncio.gather(
        *(logins.finish_redirect(deps, "ben", st.login_id, url) for _ in range(2)), return_exceptions=True
    )
    assert sum(isinstance(r, KeyConnectError) for r in res) == 1
    assert fake_oauth.count("code") == 1 and await _count(deps, Account) == 1


async def test_6_45_two_users_same_provider_account(deps, fake_oauth):
    a = await logins.start(deps, "ben", "g-platform", "claude")
    b = await logins.start(deps, "ana", "g-data", "claude")
    ua, ub = fake_oauth.approve(a.authorize_url, "acct-9"), fake_oauth.approve(b.authorize_url, "acct-9")
    res = await asyncio.gather(
        logins.finish_redirect(deps, "ben", a.login_id, ua), logins.finish_redirect(deps, "ana", b.login_id, ub)
    )
    assert sorted(r.status for r in res) == ["done", "failed"]
    assert await _count(deps, Account) == 1
    assert await _count(deps, AuditEvent, AuditEvent.action == "account.duplicate") == 1


async def test_6_54_sixth_duplicate_429_then_generic_again(deps, fake_oauth, clock):
    await connect(deps, fake_oauth, "ben", account="acct-1")
    for _ in range(5):
        _, r = await connect(deps, fake_oauth, "priya", account="acct-1")
        assert r.message == "This account can't be connected here"
        clock.advance(10 * 60)
    # the 6th attempt comes at t0+50 min
    with pytest.raises(KeyConnectError) as e:
        await connect(deps, fake_oauth, "priya", account="acct-1")
    assert e.value.status == 429
    assert await _count(deps, AuditEvent, AuditEvent.action == "account.duplicate") == 6
    clock.advance(11 * 60)  # t0+61 min: the first answer left the window
    _, r = await connect(deps, fake_oauth, "priya", account="acct-1")
    assert r.message == "This account can't be connected here"


async def test_6_14_budget_and_fee_at_connect(deps):
    with pytest.raises(KeyConnectError):
        await logins.connect_api_key(deps, "ben", "g-platform", "openrouter", {"api_key": "sk-or-1"}, None, None)
    assert await _count(deps, Account) == 0
    a = await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-1"}, 50, None)
    assert a.plan == "metered" and a.weekly_budget_usd == 50 and a.subscription_fee_usd is None


@pytest.mark.parametrize(
    ("budget", "ok"),
    [(None, False), (0, False), (1, True), (Decimal("49.50"), False), (-5, False), (100_000, True), (100_001, False)],
)
async def test_6_55_budget_range(deps, budget, ok):
    if ok:
        await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": f"sk-{budget}"}, budget, None)
    else:
        with pytest.raises(KeyConnectError):
            await logins.connect_api_key(
                deps, "ben", "g-platform", "deepseek", {"api_key": f"sk-{budget}"}, budget, None
            )


@pytest.mark.parametrize("fee", [Decimal("-1"), Decimal("0"), Decimal("19.99")])
async def test_6_55_fee_at_connect_is_ignored(deps, fee):
    """No fee is asked at connect (plan fee from the detected plan); an older app's fee is dropped, never refused."""
    a = await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": f"sk-f{fee}"}, 10, fee)
    assert a.subscription_fee_usd is None and a.fee_by_owner is False


async def test_6_15_credentials_encrypted_at_rest(deps, fake_oauth, fake_litellm):
    _, done = await connect(deps, fake_oauth)
    async with deps.sessions() as s:
        cred = await s.get(AccountCredential, done.account_id)
    plain = deps.ring.open_json(cred.ciphertext, cred.key_id)
    assert plain["access"].startswith("sk-ant-oat")
    assert plain["access"].encode() not in cred.ciphertext and plain["refresh"].encode() not in cred.ciphertext
    dep = fake_litellm.deployments[f"kc-acct-{done.account_id}"]
    assert dep["litellm_params"]["api_key"] == plain["access"] and dep["model_name"] == "anthropic/*"


async def test_6_13_new_account_private_and_mirrored(deps, fake_oauth):
    _, done = await connect(deps, fake_oauth)
    aid = str(done.account_id)
    h = await deps.redis.hgetall(f"kc:acct:{aid}")
    assert h["owner"] == "ben" and h["group"] == "g-platform" and h["status"] == "active" and h["sharing"] == "0"
    assert aid in await deps.redis.smembers("kc:group:g-platform:accounts")
    assert await deps.redis.get(f"kc:deploy:kc-acct-{aid}") == aid


async def test_7_40_new_account_defaults(deps, fake_oauth):
    async with deps.sessions() as s, s.begin():
        s.add(
            GroupSharingRules(group_id="g-platform", rules={"defaultLimit": 60, "providerHighestLimit": {"claude": 55}})
        )
    _, done = await connect(deps, fake_oauth)
    async with deps.sessions() as s:
        a = await s.get(Account, done.account_id)
    assert a.sharing_enabled is False and a.limit_pct == 55
    from keyconnect_api.accounts import store

    async with deps.sessions() as s:
        assert await store.default_limit(s, "g-platform", "x", "y", "rate_limited") is None
        assert await store.default_limit(s, "g-platform", "x", "y", "subscription_window") == 60


async def _device(deps, fake, account="gh-1", pending=3):
    st = await logins.start(deps, "ben", "g-platform", "copilot")
    fake.device_approve(st.user_code, account, pending_polls=pending)
    return st


async def test_6_35_device_code_connects_without_tokens_to_app(deps, fake_oauth, fake_litellm):
    st = await _device(deps, fake_oauth)
    waits = []

    async def sleep(s):
        waits.append(s)

    await logins.run_device_login(deps, st.login_id, sleep)
    res = await logins.status(deps, "ben", st.login_id)
    assert res.status == "done" and res.account_id and waits == [5, 5, 5, 5]
    dep = fake_litellm.deployments[f"kc-acct-{res.account_id}"]
    assert dep["litellm_params"]["api_key"].startswith("tid=")  # the Copilot token, not the GitHub token
    assert dep["model_name"] == "github-copilot/*"
    for obj in (st, res):
        assert "rt-" not in repr(obj) and "tid=" not in repr(obj) and "sk-ant" not in repr(obj)


async def test_6_52_slow_down_expiry_denial(deps, fake_oauth, clock):
    st = await _device(deps, fake_oauth)
    fake_oauth.device_script(st.user_code, ["slow_down"])
    assert await logins.poll_once(deps, st.login_id) == 10
    clock.advance(901)
    assert await logins.poll_once(deps, st.login_id) is None
    r = await logins.status(deps, "ben", st.login_id)
    assert r.status == "expired" and r.message == "The code expired, start again"
    assert await _count(deps, Account) == 0
    st2 = await _device(deps, fake_oauth)
    fake_oauth.device_script(st2.user_code, ["access_denied"])
    assert await logins.poll_once(deps, st2.login_id) is None
    assert (await logins.status(deps, "ben", st2.login_id)).message == "Sign-in was denied"


async def test_google_login_offers_the_account_chooser(deps):
    """Several Gemini accounts per person: Google shows its account chooser instead of reusing the browser
    session (Claude and ChatGPT have no such switch: the sign-out hint covers them)."""
    from urllib.parse import parse_qs, urlsplit

    st = await logins.start(deps, "ben", "g-platform", "gemini")
    prompt = parse_qs(urlsplit(st.authorize_url).query)["prompt"][0].split()
    assert "select_account" in prompt and "consent" in prompt
