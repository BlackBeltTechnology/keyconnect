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
