"""Prompt caching on Anthropic requests (gateway-runtime, change fix-claude-prompt-caching): pure `apply` over the
deployment-level kwargs. The wire behaviour is in test_compat_wire.py."""

import pytest
from keyconnect_plugin.compat import prompt_cache as pc

MSG = [{"role": "user", "content": "hi"}]


@pytest.mark.parametrize(
    "kw",
    [
        {"model": "openai/gpt-5", "messages": MSG},
        # Z.ai as keyconnect-api writes it (providers/zai_glm.json): Anthropic-compatible API on its own host
        {"model": "anthropic/glm-5", "api_base": "https://api.z.ai/api/anthropic", "messages": MSG},
        # an Anthropic API-key account the user pointed at their own gateway or proxy
        {"model": "anthropic/claude-haiku-4-5", "api_base": "https://llm-gw.example.com", "messages": MSG},
        {"model": "claude-haiku-4-5", "custom_llm_provider": "bedrock", "messages": MSG},
        {"model": "anthropic/claude-haiku-4-5", "custom_llm_provider": "vertex_ai", "messages": MSG},
    ],
)
def test_not_anthropic_is_untouched(kw):
    assert pc.apply(kw, "acompletion") is None


@pytest.mark.parametrize(
    "base", [None, "https://api.anthropic.com", "https://api.anthropic.com/v1/", "api.anthropic.com"]
)
def test_anthropic_gets_top_level_breakpoint_and_input_is_not_mutated(base):
    kw = {"model": "anthropic/claude-haiku-4-5", "messages": MSG, **({"api_base": base} if base else {})}
    out = pc.apply(kw, "acompletion")
    assert out["cache_control"] == {"type": "ephemeral"} and "cache_control" not in kw


@pytest.mark.parametrize("call_type", ["acompletion", "aresponses", "anthropic_messages"])
def test_every_dialect_pi_uses(call_type):
    # pi's KeyConnect package sends Responses: LiteLLM calls the hook as `aresponses`, then `acompletion`
    assert pc.apply({"model": "anthropic/claude-haiku-4-5", "input": "hi"}, call_type) is not None


def test_null_cache_control_is_not_a_client_breakpoint():
    # some OpenAI SDK clients serialise unset fields as null: that is no breakpoint, caching stays on
    msgs = [{"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": None}]}]
    assert pc.apply({"model": "anthropic/claude-haiku-4-5", "messages": msgs}, "acompletion") is not None


def test_tool_schema_property_named_cache_control_is_not_a_breakpoint():
    tools = [{"name": "t", "input_schema": {"type": "object", "properties": {"cache_control": {"type": "string"}}}}]
    kw = {"model": "anthropic/claude-haiku-4-5", "messages": MSG, "tools": tools}
    assert pc.apply(kw, "anthropic_messages") is not None


def test_switch_off(monkeypatch):
    monkeypatch.setenv("KEYCONNECT_ANTHROPIC_PROMPT_CACHE", "off")
    assert pc.apply({"model": "anthropic/claude-haiku-4-5", "messages": MSG}, "acompletion") is None


@pytest.mark.parametrize("where", ["system", "messages", "tools"])
def test_client_breakpoint_anywhere_wins(where):
    block = [{"type": "text", "text": "x", "cache_control": {"type": "ephemeral"}}]
    kw = {"model": "anthropic/claude-haiku-4-5", "messages": MSG, where: block}
    assert pc.apply(kw, "anthropic_messages") is None


def test_other_call_types_untouched():
    assert pc.apply({"model": "anthropic/claude-haiku-4-5", "input": "hi"}, "aembedding") is None


# ---- change prompt-caching-all-providers (D2, D6): breakpoint by upstream, not by prefix

OR_BASE = "https://openrouter.ai/api/v1"
COPILOT_BASE = "https://api.individual.githubcopilot.com"
CHAT = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}]


@pytest.mark.parametrize(
    "kw",
    [
        {"model": "openrouter/anthropic/claude-sonnet-4.5", "messages": CHAT},
        {"model": "anthropic/claude-sonnet-4.5", "custom_llm_provider": "openrouter", "messages": CHAT},
        {"model": "openrouter/anthropic/claude-sonnet-4.5", "api_base": OR_BASE, "input": "hi"},
    ],
)
def test_openrouter_anthropic_model_gets_top_level_breakpoint(kw):
    # OpenRouter's automatic caching: one top-level `cache_control` (LiteLLM forwards it through extra_body)
    out = pc.apply(kw, "acompletion")
    assert out["extra_body"] == {"cache_control": {"type": "ephemeral"}} and "extra_body" not in kw


def test_openrouter_extra_body_is_kept():
    kw = {"model": "openrouter/anthropic/claude-sonnet-4.5", "messages": CHAT, "extra_body": {"route": "fallback"}}
    assert pc.apply(kw, "acompletion")["extra_body"] == {"route": "fallback", "cache_control": {"type": "ephemeral"}}


@pytest.mark.parametrize("model", ["openrouter/openai/gpt-5", "openrouter/deepseek/deepseek-chat", "openrouter/x"])
def test_openrouter_other_models_untouched(model):
    # automatic caches (OpenAI, DeepSeek, ...) behind OpenRouter need nothing
    assert pc.apply({"model": model, "messages": CHAT}, "acompletion") is None


def test_openrouter_client_breakpoint_wins():
    msgs = [{"role": "user", "content": [{"type": "text", "text": "hi", "cache_control": {"type": "ephemeral"}}]}]
    assert pc.apply({"model": "openrouter/anthropic/claude-sonnet-4.5", "messages": msgs}, "acompletion") is None


def test_copilot_claude_gets_breakpoints_on_system_and_last_message():
    # Copilot's chat completions take Anthropic breakpoints as `copilot_cache_control` on messages (VS Code)
    msgs = [*CHAT, {"role": "assistant", "content": "ok"}, {"role": "user", "content": "more"}]
    kw = {"model": "openai/claude-sonnet-4.5", "api_base": COPILOT_BASE, "messages": msgs}
    out = pc.apply(kw, "acompletion")
    marked = [n for n, m in enumerate(out["messages"]) if m.get("copilot_cache_control")]
    assert marked == [0, 3] and out["messages"][0]["copilot_cache_control"] == {"type": "ephemeral"}
    assert all("copilot_cache_control" not in m for m in msgs)  # input not mutated


@pytest.mark.parametrize(
    "kw",
    [
        {"model": "openai/gpt-5", "api_base": COPILOT_BASE, "messages": CHAT},  # automatic cache
        {"model": "openai/claude-sonnet-4.5", "api_base": "https://llm-gw.example.com", "messages": CHAT},
        {"model": "openai/claude-sonnet-4.5", "api_base": COPILOT_BASE, "input": "hi"},  # no chat messages
        {
            "model": "openai/claude-sonnet-4.5",
            "api_base": COPILOT_BASE,
            "messages": [{**CHAT[0], "copilot_cache_control": {"type": "ephemeral"}}, CHAT[1]],
        },
    ],
)
def test_copilot_untouched(kw):
    assert pc.apply(kw, "acompletion") is None


@pytest.mark.parametrize("name", ["KEYCONNECT_PROMPT_CACHE", "KEYCONNECT_ANTHROPIC_PROMPT_CACHE"])
@pytest.mark.parametrize(
    "kw",
    [
        {"model": "anthropic/claude-haiku-4-5", "messages": MSG},
        {"model": "openrouter/anthropic/claude-sonnet-4.5", "messages": CHAT},
        {"model": "openai/claude-sonnet-4.5", "api_base": COPILOT_BASE, "messages": CHAT},
    ],
)
def test_off_switch_new_and_old_name(monkeypatch, name, kw):
    monkeypatch.setenv(name, "off")
    assert pc.apply(kw, "acompletion") is None


@pytest.mark.parametrize(
    "kw",
    [
        {"model": "chatgpt/gpt-5", "input": "hi", "prompt_cache_key": "s-1"},
        {"model": "gpt-5", "custom_llm_provider": "chatgpt", "messages": CHAT, "prompt_cache_key": "s-1"},
    ],
)
def test_chatgpt_keeps_prompt_cache_key_in_the_body(kw):
    # D3: LiteLLM's ChatGPT transform keeps only an allowlist of body keys; pi and the Codex CLI send the key in
    # the body too (LiteLLM merges extra_body after the transform)
    assert pc.apply(kw, "aresponses")["extra_body"] == {"prompt_cache_key": "s-1"}


@pytest.mark.parametrize(
    "kw",
    [
        {"model": "chatgpt/gpt-5", "input": "hi"},
        {"model": "openai/gpt-5", "input": "hi", "prompt_cache_key": "s-1"},  # OpenAI keeps it itself
    ],
)
def test_no_cache_key_to_restore(kw):
    assert pc.apply(kw, "aresponses") is None


@pytest.mark.parametrize(
    "model", ["mistral/mistral-large-latest", "deepseek/deepseek-chat", "openai/kimi-for-coding", "openai/gpt-5"]
)
def test_automatic_or_no_cache_providers_get_nothing(model):
    # Mistral has no prompt caching; DeepSeek, Kimi and OpenAI cache a stable prefix by themselves
    assert pc.apply({"model": model, "messages": CHAT}, "acompletion", "conv-1") is None


@pytest.mark.parametrize("clock", ["1", ""])
def test_test_stack_hosts_only_with_the_test_clock(monkeypatch, clock):
    # the L2 stack's fake provider stands in for Anthropic and Copilot; never honoured outside a test stack
    monkeypatch.setenv("KEYCONNECT_TEST_CLOCK", clock)
    monkeypatch.setenv("KEYCONNECT_TEST_PROMPT_CACHE_HOSTS", "fake-provider, other")
    base = "http://fake-provider:9000"
    anthropic = {"model": "anthropic/claude-haiku-4-5", "api_base": base, "messages": MSG}
    copilot = {"model": "openai/claude-sonnet-4.5", "api_base": f"{base}/v1", "messages": CHAT}
    assert (pc.target(anthropic), pc.target(copilot)) == (("anthropic", "copilot") if clock else (None, None))
