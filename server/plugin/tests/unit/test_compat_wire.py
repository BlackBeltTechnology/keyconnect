"""Claude Code compat on the wire (L1, no stack): LiteLLM's SDK with the plugin's callback against the fake provider
in process. The fake reproduces Anthropic's live answer on a Claude Max token (`claude_code_only`: 429
`rate_limit_error` "Error" without unified headers unless Claude Code's identity block is first). Through the
plugin a pi-shaped request passes in every dialect the gateway accepts (Messages, Responses bridge, Chat
Completions); an Anthropic API-key deployment is sent untouched (and so refused by the fake)."""

import httpx
import litellm
import pytest
from keyconnect_plugin.compat import claude_code
from keyconnect_plugin.hooks import KeyConnectHandler

OAT = "sk-ant-oat01-wire-token"
MODEL = "claude-haiku-5-5"
IDENTITY = claude_code.IDENTITY


@pytest.fixture
def plugin(monkeypatch, redis_kc):
    # LiteLLM filters Anthropic betas through its beta-headers config, fetched at runtime from LiteLLM's main
    # branch (which lists claude-code-20250219 for `anthropic`); the copy bundled with 1.109.1 predates it and unit
    # tests cannot resolve the remote host: load the runtime form
    from litellm import anthropic_beta_headers_manager as betas

    cfg = betas.GetAnthropicBetaHeadersConfig.load_local_beta_headers_config()
    cfg["anthropic"] = {**cfg["anthropic"], claude_code.BETA: claude_code.BETA}
    monkeypatch.setattr(betas, "_BETA_HEADERS_CONFIG", cfg)
    h = KeyConnectHandler()
    h._r = redis_kc
    monkeypatch.setattr(litellm, "callbacks", [h])
    return h


@pytest.fixture
def fake(fake_base):
    httpx.post(f"{fake_base}/_reset", json={}).raise_for_status()
    httpx.post(f"{fake_base}/_control", json={"model": MODEL, "claude_code_only": True}).raise_for_status()
    return fake_base


def upstream(base):
    (r,) = [r for r in httpx.get(f"{base}/_requests").json() if r["path"] == "/v1/messages"]
    return r["body"], {k.lower(): v for k, v in r["headers"].items()}


async def ask(dialect, base, key):
    kw = {"model": f"anthropic/{MODEL}", "api_base": base, "api_key": key, "max_tokens": 32}
    if dialect == "messages":
        return await litellm.anthropic.messages.acreate(
            messages=[{"role": "user", "content": "hi"}], system="Be brief.", **kw
        )
    if dialect == "responses":
        return await litellm.aresponses(input="hi", instructions="Be brief.", **kw)
    return await litellm.acompletion(
        messages=[{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}], **kw
    )


@pytest.mark.parametrize("dialect", ["messages", "responses", "chat"])
async def test_pi_shaped_request_passes_on_a_claude_subscription(plugin, fake, dialect):
    await ask(dialect, fake, OAT)
    body, h = upstream(fake)
    texts = [b["text"] for b in body["system"]]
    assert texts == [IDENTITY, "Be brief."]  # separate first block, the client's prompt intact after it
    assert "cache_control" not in body["system"][0]
    assert h["user-agent"] == claude_code.Settings().user_agent and h["x-app"] == "cli"
    assert {"claude-code-20250219", "oauth-2025-04-20"} <= set(h["anthropic-beta"].split(","))
    assert h["authorization"] == f"Bearer {OAT}"


@pytest.mark.parametrize("dialect", ["messages", "chat"])
async def test_api_key_deployment_is_untouched(plugin, fake, dialect):
    with pytest.raises(litellm.RateLimitError) as got:
        await ask(dialect, fake, "sk-ant-api03-wire-key")
    assert "rate_limit_error" in str(got.value)
    body, h = upstream(fake)
    assert IDENTITY not in str(body.get("system")) and "x-app" not in h
    assert "claude-cli" not in h.get("user-agent", "")
