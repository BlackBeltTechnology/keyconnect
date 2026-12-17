"""One cache figure for every provider (gateway-runtime; change prompt-caching-all-providers 3.1, D5): each provider's
own cached-token field, as LiteLLM's transform of that provider's raw answer leaves it, reaches `cache_read` in the
plugin's usage (the request event's `cache_read_tokens`). The raw answers are the providers' documented shapes, served
by the in-process fake provider (Code Assist: the module's transport seam)."""

import json

import httpx
import litellm
import pytest
from keyconnect_plugin import gemini_code_assist as gca
from keyconnect_plugin.hooks import _usage

HIT = 12000
CHAT = [{"role": "user", "content": "hi"}]


def chat_answer(model: str, usage: dict) -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1,
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": usage,
    }


OPENAI_USAGE = {
    "prompt_tokens": HIT + 10,
    "completion_tokens": 5,
    "total_tokens": HIT + 15,
    "prompt_tokens_details": {"cached_tokens": HIT},
}
# DeepSeek: prompt_cache_hit_tokens / prompt_cache_miss_tokens (api-docs.deepseek.com, context caching)
DEEPSEEK_USAGE = {
    "prompt_tokens": HIT + 10,
    "completion_tokens": 5,
    "total_tokens": HIT + 15,
    "prompt_cache_hit_tokens": HIT,
    "prompt_cache_miss_tokens": 10,
}
# Kimi / Moonshot: a top-level `cached_tokens` (platform.moonshot.ai, automatic context caching)
KIMI_USAGE = {"prompt_tokens": HIT + 10, "completion_tokens": 5, "total_tokens": HIT + 15, "cached_tokens": HIT}


@pytest.fixture
def fake(fake_base):
    httpx.post(f"{fake_base}/_reset", json={}).raise_for_status()
    return fake_base


def script(base: str, model: str, body: dict) -> None:
    httpx.post(f"{base}/_control", json={"model": model, "body": body}).raise_for_status()


@pytest.mark.parametrize(
    ("model", "usage"),
    [
        ("openai/gpt-5", OPENAI_USAGE),  # OpenAI API, Copilot, Kimi when it reports details
        ("openrouter/anthropic/claude-sonnet-4.5", OPENAI_USAGE),
        ("deepseek/deepseek-chat", DEEPSEEK_USAGE),
        ("openai/kimi-for-coding", KIMI_USAGE),
    ],
)
async def test_chat_completions_cached_field(fake, model, usage):
    upstream = model.split("/", 1)[1]
    script(fake, upstream, chat_answer(upstream, usage))
    resp = await litellm.acompletion(model=model, messages=CHAT, api_base=f"{fake}/v1", api_key="k")
    assert _usage(resp)["cache_read"] == HIT


async def test_responses_cached_field(fake):
    # OpenAI API and ChatGPT over the Responses API: input_tokens_details.cached_tokens
    usage = {
        "input_tokens": HIT + 10,
        "output_tokens": 5,
        "total_tokens": HIT + 15,
        "input_tokens_details": {"cached_tokens": HIT},
        "output_tokens_details": {"reasoning_tokens": 0},
    }
    msg = {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": "ok", "annotations": []}],
    }
    body = {
        "id": "resp_1",
        "object": "response",
        "created_at": 1,
        "status": "completed",
        "model": "gpt-5",
        "output": [msg],
        "usage": usage,
    }
    script(fake, "gpt-5", body)
    resp = await litellm.aresponses(model="openai/gpt-5", input="hi", api_base=f"{fake}/v1", api_key="k")
    assert _usage(resp)["cache_read"] == HIT


async def test_anthropic_cached_field(fake):
    # Anthropic (Claude, API key, Z.ai): cache_read_input_tokens beside the uncached input_tokens
    body = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-4-5",
        "content": [{"type": "text", "text": "ok"}],
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": HIT,
            "cache_creation_input_tokens": 7,
        },
    }
    script(fake, "claude-haiku-4-5", body)
    resp = await litellm.acompletion(
        model="anthropic/claude-haiku-4-5", messages=CHAT, api_base=fake, api_key="sk-ant-api03-x", max_tokens=8
    )
    assert _usage(resp)["cache_read"] == HIT


async def test_code_assist_cached_field(monkeypatch):
    # Gemini (Code Assist): usageMetadata.cachedContentTokenCount
    usage = {"promptTokenCount": HIT + 10, "candidatesTokenCount": 5, "totalTokenCount": HIT + 15}
    usage["cachedContentTokenCount"] = HIT
    cand = {"content": {"role": "model", "parts": [{"text": "ok"}]}, "finishReason": "STOP", "index": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["request"]
        return httpx.Response(200, json={"response": {"candidates": [cand], "usageMetadata": usage}})

    monkeypatch.setattr(gca, "transport", httpx.MockTransport(handler))
    monkeypatch.setattr(
        litellm, "custom_provider_map", [{"provider": gca.PROVIDER, "custom_handler": gca.GeminiCodeAssist()}]
    )
    litellm.utils.custom_llm_setup()
    resp = await litellm.acompletion(
        model=f"{gca.PROVIDER}/gemini-2.5-pro",
        messages=CHAT,
        api_base="https://cloudcode-pa.test",
        api_key="ya29.t",
        extra_body={"project": "p"},
    )
    assert _usage(resp)["cache_read"] == HIT
