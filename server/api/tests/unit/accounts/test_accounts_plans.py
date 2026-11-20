"""Plan and fee from the provider login (subscription-accounts "Plan fee from the detected plan"): no fee is asked
at connect; the login's plan maps to a price in the provider definition; unknown plan = unknown fee; the owner
may set the fee later; accounts connected before keep an owner-typed fee and lose the prefilled default."""

from decimal import Decimal

import pytest
from keyconnect_api.accounts import definitions, logins, plans
from keyconnect_api.db.models import Account
from keyconnect_api.errors import KeyConnectError

CLAUDE_ULTRA = {"organization": {"organization_type": "claude_max", "rate_limit_tier": "default_claude_max_20x"}}
CLAUDE_MAX = {"organization": {"organization_type": "claude_max", "rate_limit_tier": "default_claude_max_5x"}}
CLAUDE_PRO = {"organization": {"organization_type": "claude_pro", "rate_limit_tier": "default_claude_ai"}}


async def connect(deps, fake, provider="claude", account="acct-1", **kw):
    st = await logins.start(deps, "ben", "g-platform", provider, **kw)
    return await logins.finish_redirect(deps, "ben", st.login_id, fake.approve(st.authorize_url, account))


async def _acc(deps, aid) -> Account:
    async with deps.sessions() as s:
        return await s.get(Account, aid)


@pytest.mark.parametrize(
    ("answer", "name", "fee"),
    [(CLAUDE_ULTRA, "Ultra", Decimal(200)), (CLAUDE_MAX, "Max", Decimal(100)), (CLAUDE_PRO, "Pro", Decimal(20))],
)
async def test_claude_plan_and_fee_from_the_profile(deps, fake_oauth, answer, name, fee):
    fake_oauth.plans["acct-1"] = answer
    done = await connect(deps, fake_oauth)
    a = await _acc(deps, done.account_id)
    assert (a.plan_name, a.subscription_fee_usd, a.fee_by_owner) == (name, fee, False)
    call = next(c for c in fake_oauth.calls if c["kind"] == "plan")
    assert call["path"].endswith("/api/oauth/profile") and call["auth"].startswith("Bearer ")


async def test_unknown_plan_has_no_fee(deps, fake_oauth):
    fake_oauth.plans["acct-1"] = {"organization": {"organization_type": "claude_enterprise"}}
    a = await _acc(deps, (await connect(deps, fake_oauth)).account_id)
    assert (a.plan_name, a.subscription_fee_usd) == ("", None)


async def test_profile_failure_still_connects(deps, fake_oauth):
    fake_oauth.script("plan", (500, {"error": "down"}))
    done = await connect(deps, fake_oauth)
    a = await _acc(deps, done.account_id)
    assert done.status == "done" and (a.plan_name, a.subscription_fee_usd) == ("", None)


async def test_fee_sent_by_an_older_app_is_ignored(deps, fake_oauth):
    fake_oauth.plans["acct-1"] = CLAUDE_ULTRA
    a = await _acc(deps, (await connect(deps, fake_oauth, fee_usd=Decimal(20))).account_id)
    assert a.subscription_fee_usd == Decimal(200)
    b = await _acc(deps, (await connect(deps, fake_oauth, account="acct-2", fee_usd=Decimal(20))).account_id)
    assert b.subscription_fee_usd is None


@pytest.mark.parametrize(
    ("plan", "name", "fee"), [("plus", "Plus", Decimal(20)), ("pro", "Pro", None), ("x", "", None)]
)
async def test_chatgpt_plan_from_the_token(deps, fake_oauth, plan, name, fee):
    fake_oauth.access_prefix = "jwt"
    fake_oauth.plans["c-1"] = {"https://api.openai.com/auth": {"chatgpt_plan_type": plan}}
    a = await _acc(deps, (await connect(deps, fake_oauth, "chatgpt", "c-1")).account_id)
    assert (a.plan_name, a.subscription_fee_usd) == (name, fee)


async def test_gemini_ai_pro(deps, fake_oauth):
    fake_oauth.plans["g-1"] = {"currentTier": {"id": "standard-tier"}, "paidTier": {"id": "g1-pro-tier"}}
    a = await _acc(deps, (await connect(deps, fake_oauth, "gemini", "g-1")).account_id)
    assert (a.plan_name, a.subscription_fee_usd) == ("AI Pro", Decimal("19.99"))


async def test_owner_fee_wins_until_cleared(deps, fake_oauth):
    fake_oauth.plans["acct-1"] = CLAUDE_ULTRA
    aid = (await connect(deps, fake_oauth)).account_id
    a = await plans.set_fee(deps, "ben", aid, Decimal("180.50"))
    assert (a.subscription_fee_usd, a.fee_by_owner) == (Decimal("180.50"), True)
    st = await logins.start(deps, "ben", "g-platform", "claude", account_id=aid)  # sign in again: plan re-read
    await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url, "acct-1"))
    assert (await _acc(deps, aid)).subscription_fee_usd == Decimal("180.50")
    a = await plans.set_fee(deps, "ben", aid, None)
    assert (a.subscription_fee_usd, a.fee_by_owner) == (Decimal(200), False)
    for bad in (Decimal(-1), Decimal("1.234"), Decimal(100_001)):
        with pytest.raises(KeyConnectError) as e:
            await plans.set_fee(deps, "ben", aid, bad)
        assert e.value.status == 400
    with pytest.raises(KeyConnectError) as e:
        await plans.set_fee(deps, "priya", aid, Decimal(10))
    assert e.value.status == 404


async def test_sign_in_again_updates_a_changed_plan(deps, fake_oauth):
    fake_oauth.plans["acct-1"] = CLAUDE_PRO
    aid = (await connect(deps, fake_oauth)).account_id
    fake_oauth.plans["acct-1"] = CLAUDE_MAX
    st = await logins.start(deps, "ben", "g-platform", "claude", account_id=aid)
    await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url, "acct-1"))
    a = await _acc(deps, aid)
    assert (a.plan_name, a.subscription_fee_usd) == ("Max", Decimal(100))


async def _legacy(deps, aid, fee):
    """An account connected before plan detection: no plan read yet, the fee the connect sheet sent."""
    async with deps.sessions() as s, s.begin():
        a = await s.get(Account, aid)
        a.plan_name, a.subscription_fee_usd, a.fee_by_owner = None, fee, False


async def test_backfill_replaces_the_prefilled_default(deps, fake_oauth):
    """Staging showed "for $20.00 fee" on a Max account: the desktop prefilled Claude's old `defaultFeeUsd` 20."""
    fake_oauth.plans["acct-1"] = CLAUDE_ULTRA
    a1 = (await connect(deps, fake_oauth)).account_id
    a2 = (await connect(deps, fake_oauth, account="acct-2")).account_id
    await _legacy(deps, a1, Decimal(20))  # the prefilled default: replaced by the detected price
    await _legacy(deps, a2, Decimal(90))  # typed by the owner: kept
    k = await logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": "zai-1"}, None, None)
    await _legacy(deps, k.id, Decimal(15))  # zai_glm's old default, no detection: unknown
    assert await plans.backfill_due(deps) == 3
    got = [await _acc(deps, x) for x in (a1, a2, k.id)]
    assert [(a.plan_name, a.subscription_fee_usd, a.fee_by_owner) for a in got] == [
        ("Ultra", Decimal(200), False),
        ("", Decimal(90), True),
        ("", None, False),
    ]
    assert await plans.backfill_due(deps) == 0


def test_price_tables_are_documented():
    for pid in ("claude", "chatgpt", "gemini"):
        d = definitions.shipped()[pid]
        assert d.plans is not None and d.plans.prices_source.startswith("https://") and d.plans.prices_checked
        assert set(d.plans.prices_usd) <= set(d.plans.names.values())
    assert all(d.default_fee_usd is None for d in definitions.shipped().values())
