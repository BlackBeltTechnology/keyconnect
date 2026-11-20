"""Provider definitions are versioned data with one contract test each (tasks 6.1, 6.4, 3.38, 3.40).

Each contract runs the provider's login, identity, refresh and deployment build against the fake OAuth
server (real provider endpoints are not callable in tests).
"""

from urllib.parse import parse_qs, urlsplit

import pytest
from keyconnect_api.accounts import definitions, deployments, oauth
from keyconnect_api.accounts.definitions import Definition

DEFS = definitions.shipped()


async def _browser_login(d: Definition, fake, provider, account: str) -> oauth.TokenSet:
    verifier, challenge = oauth.pkce_pair()
    state = oauth.new_state()
    url = oauth.authorize_url(d, state, challenge)
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith(d.oauth.authorize_url + "?")
    assert q["code_challenge_method"] == "S256" and q["code_challenge"] == challenge
    assert q["client_id"] == d.oauth.client_id and q["state"] == state
    assert q["redirect_uri"] == f"http://localhost:{d.oauth.loopback.port}{d.oauth.loopback.path}"
    assert verifier not in url
    code, got_state, err = oauth.check_redirect(d, fake.approve(url, account))
    assert got_state == state and err is None
    tokens = await provider.exchange_code(d, code, verifier, state)
    call = fake.calls[-1]
    assert call["path"] == urlsplit(d.oauth.token_url).path
    assert oauth.challenge_of(call["body"]["code_verifier"]) == challenge
    return tokens


async def _device_login(d: Definition, fake, provider, account: str) -> oauth.TokenSet:
    start = await provider.device_start(d)
    assert start.user_code and start.interval_s == 5 and start.expires_in_s == 900
    fake.device_approve(start.user_code, account, pending_polls=1)
    assert (await provider.device_poll(d, start.device_code)).status == "pending"
    done = await provider.device_poll(d, start.device_code)
    assert done.status == "done" and done.tokens is not None
    return done.tokens


async def _refresh_rotates(d: Definition, fake, provider, t: oauth.TokenSet) -> None:
    assert t.refresh
    t2 = await provider.refresh(d, t.refresh)
    assert t2.access != t.access and t2.refresh != t.refresh
    assert fake.calls[-1]["body"]["grant_type"] == "refresh_token"
    with pytest.raises(oauth.ProviderError) as e:  # the rotated-out token is now invalid
        await provider.refresh(d, t.refresh)
    assert e.value.kind == "invalid_grant"


def _deployment(d: Definition, key: str, api_base: str | None = None) -> dict:
    info = deployments.model_info(
        dep_id="dep-1",
        account_id="a1",
        owner="u1",
        group="g1",
        plan=d.plan,
        status="active",
        models=[],
        token_expires_ms=1,
    )
    body = deployments.new_body(d, key, info, api_base)
    assert body["model_name"] == f"{d.deployment.model_prefix}/*"
    assert body["litellm_params"]["api_key"] == key
    assert key not in str(body["litellm_params"].get("extra_headers", {}))
    return body


async def contract_claude(d, fake, provider):
    t = await _browser_login(d, fake, provider, "acct-claude")
    assert t.access.startswith("sk-ant-oat")
    assert fake.calls[-1]["body"]["state"]  # Anthropic wants state in the exchange
    assert await provider.account_id(d, t) == "acct-claude"
    await _refresh_rotates(d, fake, provider, t)
    p = _deployment(d, t.access)["litellm_params"]
    assert p["model"] == "anthropic/*" and "custom_llm_provider" not in p and "api_base" not in p
    assert d.quota.headers == "anthropic_unified"


async def contract_gemini(d, fake, provider):
    t = await _browser_login(d, fake, provider, "g-123")
    assert fake.calls[-1]["body"]["client_secret"] == d.oauth.client_secret
    assert await provider.account_id(d, t) == "g-123"
    await _refresh_rotates(d, fake, provider, t)
    p = _deployment(d, t.access)["litellm_params"]
    assert p["custom_llm_provider"] == "kc_gemini_code_assist"


async def contract_kimi(d, fake, provider):
    fake.access_prefix = "jwt"
    t = await _device_login(d, fake, provider, "kimi-1")
    assert await provider.account_id(d, t) == "kimi-1"
    await _refresh_rotates(d, fake, provider, t)
    p = _deployment(d, t.access)["litellm_params"]
    assert p["model"] == "openai/*" and p["api_base"] == "https://api.kimi.com/coding/v1"


async def contract_chatgpt(d, fake, provider):
    assert d.oauth.loopback.port == 1455 and d.oauth.loopback.path == "/auth/callback"
    t = await _browser_login(d, fake, provider, "user-gpt")
    assert await provider.account_id(d, t) == "user-gpt"
    await _refresh_rotates(d, fake, provider, t)
    p = _deployment(d, t.access)["litellm_params"]
    assert p["model"] == "chatgpt/*" and p["custom_llm_provider"] == "chatgpt"  # spike 2.10


async def contract_copilot(d, fake, provider):
    gh = await _device_login(d, fake, provider, "gh-42")
    assert await provider.account_id(d, gh) == "gh-42"
    ex = await provider.exchange(d, gh.access)
    assert ex.token != gh.access and ex.api_base == "https://api.individual.githubcopilot.com"
    p = _deployment(d, ex.token, ex.api_base)["litellm_params"]
    assert p["model"] == "openai/*" and p["api_base"] == ex.api_base  # spike 2.10 fallback
    assert {
        "copilot-integration-id",
        "editor-version",
        "editor-plugin-version",
        "openai-intent",
        "x-github-api-version",
    } <= set(p["extra_headers"])
    fake.revoke(gh.access)
    with pytest.raises(oauth.ProviderError) as e:
        await provider.exchange(d, gh.access)
    assert e.value.kind == "invalid_grant"  # GitHub 401 on the exchange = needs login (G31)


async def contract_zai_glm(d, fake, provider):
    p = _deployment(d, "zai-key")["litellm_params"]
    assert d.login == "api_key" and d.plan == "subscription_window"
    assert p["model"] == "anthropic/*" and p["api_base"] == "https://api.z.ai/api/anthropic"


async def _api_key(d, prefix_model: str):
    assert d.login == "api_key" and d.needs_weekly_budget
    assert _deployment(d, "sk-test")["litellm_params"]["model"] == prefix_model


async def contract_openai_api(d, fake, provider):
    await _api_key(d, "openai/*")


async def contract_anthropic_api(d, fake, provider):
    await _api_key(d, "anthropic/*")


async def contract_deepseek(d, fake, provider):
    await _api_key(d, "deepseek/*")
    assert d.plan == "metered"


async def contract_openrouter(d, fake, provider):
    await _api_key(d, "openrouter/*")
    assert d.plan == "prepaid"


async def contract_mistral(d, fake, provider):
    await _api_key(d, "mistral/*")


CONTRACTS = {name.removeprefix("contract_"): fn for name, fn in globals().items() if name.startswith("contract_")}


def test_every_provider_has_a_contract_test():
    """Spec: a provider definition added without a contract test fails the suite."""
    assert set(DEFS) == set(CONTRACTS)


def test_hand_written_list():
    """Hand-written definitions (logins and the v1 API keys); every other LiteLLM provider is generated."""
    assert set(DEFS) == set(definitions.V1_SUBSCRIPTIONS) | set(definitions.V1_API_KEYS)
    assert not any(d.generated for d in DEFS.values())


@pytest.mark.parametrize("provider_id", sorted(DEFS))
async def test_provider_contract(provider_id, fake_oauth, provider):
    await CONTRACTS[provider_id](DEFS[provider_id], fake_oauth, provider)


def test_copilot_native_vs_fallback_by_definition():
    """3.38: the spike flag lives in the definition: native `github_copilot/*` vs the `openai/` fallback."""
    d = DEFS["copilot"]
    native = d.model_copy(
        update={
            "deployment": d.deployment.model_copy(
                update={
                    "litellm_model": "github_copilot/*",
                    "api_base": None,
                    "extra_headers": {},
                    "api_base_from_exchange": None,
                }
            )
        }
    )
    p = _deployment(native, "cop-tok")["litellm_params"]
    assert p == {"model": "github_copilot/*", "api_key": "cop-tok"}
    p = _deployment(d, "cop-tok", "https://api.githubcopilot.com")["litellm_params"]
    assert p["model"] == "openai/*" and p["api_base"] and p["extra_headers"]["copilot-integration-id"]


def test_custom_provider_only_where_litellm_lacks_one():
    """3.40: no custom provider for anthropic, openai, gemini or other natively supported providers."""
    natives = {"anthropic", "openai", "gemini", "deepseek", "openrouter", "mistral", "chatgpt"}
    custom = {d.deployment.custom_llm_provider for d in DEFS.values()} - {None}
    assert custom <= {"chatgpt", "kc_gemini_code_assist"}
    assert not (custom - {"chatgpt"}) & natives


@pytest.mark.parametrize("pid", ["kimi", "zai_glm", "copilot"])
def test_reasoning_models_deployed_with_supports_reasoning(pid):
    """Their wildcard deployments (`openai/*`, `anthropic/*`) serve ids LiteLLM's cost map lacks under that provider
    (`openai/kimi-k2.6`): without the flag LiteLLM refuses reasoning requests with 400 (conformance finding)."""
    info = _deployment(DEFS[pid], "tok", "https://x.example")["model_info"]
    assert info["supports_reasoning"] is True and info["id"] == "dep-1" and info["kc_account"] == "a1"


def test_providers_of_known_models_add_no_capability_flags():
    """Claude, Gemini, ChatGPT deploy under their own LiteLLM provider: the cost map answers for them."""
    for pid in ("claude", "gemini", "chatgpt", "openai_api", "anthropic_api"):
        assert "supports_reasoning" not in _deployment(DEFS[pid], "tok")["model_info"]
