"""A second (third...) account of the same provider, for every login kind (subscription-accounts "Several accounts
of one provider", "Same identity connected again", "Provider email shown to the owner"): a different identity
connects as "<Provider> 2", the same identity is refused naming the email (or login) the provider returned for
this login; the email is stored at connect and backfilled on refresh (token response or profile endpoint).

Tests marked `deps` need Postgres (Docker); the rest are Docker-free."""

import pytest
from keyconnect_api.accounts import definitions, logins, naming, oauth, refresh
from keyconnect_api.accounts.oauth import TokenSet
from keyconnect_api.db.models import Account
from keyconnect_api.errors import KeyConnectError

SHIPPED = definitions.shipped()


# ------------------------------------------------------------------ Docker-free: message and identity
def test_same_identity_names_the_email_the_provider_returned():
    assert naming.same_identity(SHIPPED["claude"], "Claude1", "bob@example.com") == (
        "This Claude account (bob@example.com) is already connected as 'Claude1'. To add another one, sign out "
        "of claude.ai in your browser first, or use another browser profile."
    )
    assert naming.same_identity(SHIPPED["gemini"], "Gemini", "g@example.com").startswith(
        "This Gemini account (g@example.com) is already connected as 'Gemini'. To add another one, choose"
    )
    assert naming.same_identity(SHIPPED["copilot"], "Copilot", "octocat").startswith(
        f"This {SHIPPED['copilot'].name} account (octocat) is already connected as 'Copilot'."
    )
    # nothing returned (Kimi's token carries no email): the message names only the account
    assert naming.same_identity(SHIPPED["kimi"], "Kimi").startswith(
        f"This {SHIPPED['kimi'].name} account is already connected as 'Kimi'."
    )
    assert naming.same_identity(SHIPPED["deepseek"], "Team", "x@example.com") == (
        "This key is already connected as 'Team'."
    )


@pytest.mark.parametrize(
    ("pid", "who"),
    [("claude", "p-1@example.com"), ("chatgpt", "p-1@example.com"), ("gemini", "p-1@example.com")],
)
async def test_identity_returns_the_email(provider, fake_oauth, pid, who):
    fake_oauth.access_prefix = "jwt"
    t = TokenSet(**_pair(fake_oauth, "p-1"))
    assert await provider.identity(SHIPPED[pid], t) == ("p-1", who)


async def test_github_login_when_the_email_is_private(provider, fake_oauth):
    t = TokenSet(**_pair(fake_oauth, "octocat"))
    assert (await provider.identity(SHIPPED["copilot"], t))[1] == "octocat@example.com"
    fake_oauth.script("userinfo", (200, {"id": 7, "login": "octocat", "email": None}))
    assert await provider.identity(SHIPPED["copilot"], t) == ("7", "octocat")


def test_email_in_a_refresh_response(fake_oauth):
    t = TokenSet(**_pair(fake_oauth, "p-1"))
    assert oauth.who_in(SHIPPED["claude"], t) == "p-1@example.com"  # account.email_address
    assert oauth.who_in(SHIPPED["chatgpt"], t) == "p-1@example.com"  # id_token email claim
    assert oauth.who_in(SHIPPED["claude"], TokenSet("x", None, None, {"access_token": "x"})) is None
    assert oauth.who_in(SHIPPED["gemini"], t) is None  # userinfo source: the profile call reads it


async def test_profile_email(provider, fake_oauth):
    at = _pair(fake_oauth, "p-1")["access"]
    assert await provider.profile_email(SHIPPED["claude"], at) == "p-1@example.com"  # /api/oauth/profile
    assert await provider.profile_email(SHIPPED["gemini"], at) == "p-1@example.com"  # userinfo
    assert await provider.profile_email(SHIPPED["kimi"], at) is None  # no profile endpoint
    fake_oauth.script("plan", (500, {}))
    assert await provider.profile_email(SHIPPED["claude"], at) is None  # never raises


def _pair(fake, account: str) -> dict:
    raw = fake._pair(account)
    return {"access": raw["access_token"], "refresh": raw.get("refresh_token"), "expires_in": 3600, "raw": raw}


# ------------------------------------------------------------------ Postgres (Docker): two accounts per kind
async def _browser(deps, fake, provider, account, user="ben"):
    st = await logins.start(deps, user, "g-platform", provider)
    return await logins.finish_redirect(deps, user, st.login_id, fake.approve(st.authorize_url, account))


async def _device(deps, fake, provider, account, user="ben"):
    st = await logins.start(deps, user, "g-platform", provider)
    fake.device_approve(st.user_code, account)

    async def sleep(_s):
        return None

    await logins.run_device_login(deps, st.login_id, sleep)
    return await logins.status(deps, user, st.login_id)


async def _acc(deps, aid) -> Account:
    async with deps.sessions() as s:
        return await s.get(Account, aid)


@pytest.mark.parametrize(
    ("pid", "kind", "who"),
    [
        ("claude", "browser", "a-1@example.com"),
        ("chatgpt", "browser", "a-1@example.com"),
        ("gemini", "browser", "a-1@example.com"),
        ("copilot", "device", "a-1@example.com"),
        ("kimi", "device", None),
    ],
)
async def test_second_account_per_provider(deps, fake_oauth, pid, kind, who):
    if pid in ("chatgpt", "kimi"):
        fake_oauth.access_prefix = "jwt"
    go = _browser if kind == "browser" else _device
    one = await go(deps, fake_oauth, pid, "a-1")
    two = await go(deps, fake_oauth, pid, "a-2")
    name = SHIPPED[pid].name
    assert (one.status, two.status) == ("done", "done")
    a, b = await _acc(deps, one.account_id), await _acc(deps, two.account_id)
    assert (a.label, b.label) == (name, f"{name} 2")
    assert a.provider_email == who  # stored at connect
    assert (one.account_label, one.account_email) == (name, who)  # the app's and the browser's done page
    dup = await go(deps, fake_oauth, pid, "a-1")
    assert dup.status == "failed"
    assert dup.message == naming.same_identity(SHIPPED[pid], name, who)
    if who:
        assert f"({who})" in dup.message


async def test_api_key_second_key_and_same_key(deps):
    a = await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-1"}, 50, None)
    b = await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-2"}, 50, None)
    assert (a.label, b.label) == ("DeepSeek", "DeepSeek 2")
    with pytest.raises(KeyConnectError) as e:
        await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-1"}, 50, None)
    assert e.value.status == 409 and e.value.message == "This key is already connected as 'DeepSeek'."


async def test_own_duplicate_fills_the_missing_email(deps, fake_oauth):
    """Claude1 connected before emails were stored: the refused login tells which account it is."""
    one = await _browser(deps, fake_oauth, "claude", "a-1")
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, one.account_id)).provider_email = None
    dup = await _browser(deps, fake_oauth, "claude", "a-1")
    assert "(a-1@example.com)" in dup.message
    assert (await _acc(deps, one.account_id)).provider_email == "a-1@example.com"


@pytest.mark.parametrize("answer_has_account", [True, False])
async def test_refresh_backfills_the_email(deps, fake_oauth, answer_has_account):
    one = await _browser(deps, fake_oauth, "claude", "a-1")
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, one.account_id)).provider_email = None
    if not answer_has_account:  # the refresh answer lacks `account`: the profile endpoint is read instead
        raw = fake_oauth._pair("a-1")
        raw.pop("account")
        fake_oauth.script("refresh", (200, raw))
    assert await refresh.refresh_account(deps, one.account_id) == "refreshed"
    assert (await _acc(deps, one.account_id)).provider_email == "a-1@example.com"
    assert fake_oauth.count("plan") == (0 if answer_has_account else 1) + 1  # +1: plan detection at connect
