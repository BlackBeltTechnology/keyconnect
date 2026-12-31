"""Claude Code compat on the wire (L1, no stack): LiteLLM's SDK with the plugin's callback against the fake provider
in process. The fake reproduces Anthropic's live answer on a Claude Max token (`claude_code_only`: 429
`rate_limit_error` "Error" without unified headers unless Claude Code's identity block is first). Through the
plugin a pi-shaped request passes in every dialect the gateway accepts (Messages, Responses bridge, Chat
Completions); an Anthropic API-key deployment is sent untouched (and so refused by the fake)."""

import json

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
    # branch (which lists claude-code-20250219 for `anthropic`); the copy bundled with LiteLLM predates it and unit
    # tests cannot resolve the remote host: load the runtime form
    from litellm import anthropic_beta_headers_manager as betas

    cfg = betas.GetAnthropicBetaHeadersConfig.load_local_beta_headers_config()
    cfg["anthropic"] = {**cfg["anthropic"], claude_code.BETA: claude_code.BETA}
    monkeypatch.setattr(betas, "_BETA_HEADERS_CONFIG", cfg)
    h = KeyConnectHandler()
    h._r = redis_kc
    monkeypatch.setattr(litellm, "callbacks", [h])
    return h


@pytest.fixture(autouse=True)
def fake_is_anthropic(monkeypatch):
    """The in-process fake stands in for api.anthropic.com (prompt caching only targets Anthropic's own host)."""
    from keyconnect_plugin.compat import prompt_cache

    monkeypatch.setattr(prompt_cache, "ANTHROPIC_HOSTS", prompt_cache.ANTHROPIC_HOSTS | {"127.0.0.1"})


@pytest.fixture
def fake(fake_base):
    httpx.post(f"{fake_base}/_reset", json={}).raise_for_status()
    httpx.post(f"{fake_base}/_control", json={"model": MODEL, "claude_code_only": True}).raise_for_status()
    return fake_base


def upstream(base):
    (r,) = [r for r in httpx.get(f"{base}/_requests").json() if r["path"] == "/v1/messages"]
    return r["body"], {k.lower(): v for k, v in r["headers"].items()}


async def ask(dialect, base, key, stream=False):
    kw = {"model": f"anthropic/{MODEL}", "api_base": base, "api_key": key, "max_tokens": 32}
    if stream:
        kw["stream"] = True
        if dialect == "messages":
            r = await litellm.anthropic.messages.acreate(
                messages=[{"role": "user", "content": "hi"}], system="Be brief.", **kw
            )
        elif dialect == "responses":
            r = await litellm.aresponses(input="hi", instructions="Be brief.", **kw)
        else:
            r = await litellm.acompletion(
                messages=[{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}], **kw
            )
        async for _ in r:
            pass
        return r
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


CACHE = {"type": "ephemeral"}


@pytest.mark.parametrize("dialect", ["messages", "responses", "chat"])
@pytest.mark.parametrize("key", [OAT, "sk-ant-api03-wire-key"])
@pytest.mark.parametrize("stream", [False, True])
async def test_prompt_caching_is_on_for_anthropic(plugin, fake, dialect, key, stream):
    """gateway-runtime "Prompt caching on Anthropic requests": without it every turn re-sends the whole context
    uncached (0.4.0 drained Claude 5-hour windows in minutes). pi always streams."""
    try:
        await ask(dialect, fake, key, stream)
    except litellm.RateLimitError:
        pass  # the fake refuses API keys on a Claude-Code-only model; the upstream body is what counts
    body, _ = upstream(fake)
    assert body.get("cache_control") == CACHE
    assert "cache_control" not in body["system"][0]  # identity block carries no breakpoint of its own


@pytest.mark.parametrize("dialect", ["messages", "responses", "chat"])
async def test_anthropic_compatible_host_gets_no_breakpoint(plugin, fake, monkeypatch, dialect):
    """Z.ai and other Anthropic-compatible hosts (`anthropic/*` with their own api_base) are left alone."""
    from keyconnect_plugin.compat import prompt_cache

    monkeypatch.setattr(prompt_cache, "ANTHROPIC_HOSTS", frozenset({"api.anthropic.com"}))
    try:
        await ask(dialect, fake, "sk-zai-wire-key")
    except litellm.RateLimitError:
        pass
    body, _ = upstream(fake)
    assert "cache_control" not in body


async def test_client_breakpoints_are_kept_and_none_added(plugin, fake):
    kw = {"model": f"anthropic/{MODEL}", "api_base": fake, "api_key": OAT, "max_tokens": 32}
    await litellm.anthropic.messages.acreate(
        messages=[{"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": CACHE}]}],
        system=[{"type": "text", "text": "Be brief.", "cache_control": CACHE}],
        **kw,
    )
    body, _ = upstream(fake)
    assert "cache_control" not in body
    assert body["system"][-1]["cache_control"] == CACHE
    assert body["messages"][0]["content"][0]["cache_control"] == CACHE


@pytest.mark.parametrize("dialect", ["messages", "chat"])
async def test_api_key_deployment_is_untouched(plugin, fake, dialect):
    with pytest.raises(litellm.RateLimitError) as got:
        await ask(dialect, fake, "sk-ant-api03-wire-key")
    assert "rate_limit_error" in str(got.value)
    body, h = upstream(fake)
    assert IDENTITY not in str(body.get("system")) and "x-app" not in h
    assert "claude-cli" not in h.get("user-agent", "")


@pytest.mark.parametrize("dialect", ["messages", "chat"])
async def test_compat_prefix_is_byte_stable_between_turns(plugin, fake, dialect):
    """prompt-caching-all-providers D4: every compat addition (identity block, headers, breakpoint) is constant, so
    turn 2's upstream body repeats turn 1's byte for byte up to turn 1's last message (else no cache read)."""
    kw = {"model": f"anthropic/{MODEL}", "api_base": fake, "api_key": OAT, "max_tokens": 32}
    turn1 = [{"role": "user", "content": "hi"}]
    turn2 = [*turn1, {"role": "assistant", "content": "Hello."}, {"role": "user", "content": "more"}]
    for msgs in (turn1, turn1, turn2):
        if dialect == "messages":
            await litellm.anthropic.messages.acreate(messages=msgs, system="Be brief.", **kw)
        else:
            await litellm.acompletion(messages=[{"role": "system", "content": "Be brief."}, *msgs], **kw)
    reqs = [r for r in httpx.get(f"{fake}/_requests").json() if r["path"] == "/v1/messages"]
    a, again, b = (r["body"] for r in reqs)
    assert json.dumps(a, sort_keys=True) == json.dumps(again, sort_keys=True)  # same conversation, same bytes
    assert {k: v for k, v in a.items() if k != "messages"} == {k: v for k, v in b.items() if k != "messages"}
    assert json.dumps(b["messages"][: len(a["messages"])]) == json.dumps(a["messages"])
    ha, hb = ({k.lower(): v for k, v in r["headers"].items() if k.lower() != "content-length"} for r in reqs[::2])
    assert ha == hb
