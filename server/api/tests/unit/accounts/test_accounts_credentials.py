"""`credentials.credential_for` (frozen for WP-gateway's count_tokens forwarding)."""

from keyconnect_api.accounts import credentials, logins, refresh
from keyconnect_api.db.models import Account, AccountCredential

from .test_accounts_logins import connect


async def test_current_claude_credential(deps, fake_oauth):
    _, done = await connect(deps, fake_oauth)
    c = await credentials.credential_for(done.account_id, deps)
    assert c is not None and c.api_key.startswith("sk-ant-oat")
    assert c.api_base is None and c.custom_llm_provider is None and c.headers == {}


async def test_api_key_account_with_base_and_chatgpt_provider(deps, fake_oauth):
    a = await logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": "zai-key"}, None, None)
    c = await credentials.credential_for(a.id, deps)
    assert c is not None and c.api_key == "zai-key" and c.api_base == "https://api.z.ai/api/anthropic"
    st = await logins.start(deps, "ben", "g-platform", "chatgpt")
    done = await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url, "u2"))
    c = await credentials.credential_for(done.account_id, deps)
    assert c is not None and c.custom_llm_provider == "chatgpt"


async def test_expired_or_not_active_is_none(deps, fake_oauth, clock):
    _, done = await connect(deps, fake_oauth)
    async with deps.sessions() as s, s.begin():
        (await s.get(AccountCredential, done.account_id)).access_expires_at = refresh._dt(clock.t - 1)
    assert await credentials.credential_for(done.account_id, deps) is None
    _, d2 = await connect(deps, fake_oauth, account="acct-2")
    async with deps.sessions() as s, s.begin():
        (await s.get(Account, d2.account_id)).status = "needs_login"
    assert await credentials.credential_for(d2.account_id, deps) is None
    assert fake_oauth.count("refresh") == 0  # never refreshes in the call
