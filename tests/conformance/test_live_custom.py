"""Live conformance on an OpenAI-compatible endpoint of your own (a local gateway, a self-hosted model): pi through
KeyConnect (edge -> LiteLLM -> the endpoint), 3 turns with reasoning and tools, turn 3 with 2 parallel tool calls,
then a plain streamed answer. Runs only with KC_CONFORMANCE_LIVE=1 and these set (local only; the conformance-live
workflow runs the dedicated accounts):

  KC_LIVE_CUSTOM_BASE   the endpoint as the stack's LiteLLM reaches it, e.g. http://host.docker.internal:20128/v1
  KC_LIVE_CUSTOM_KEY    its API key
  KC_LIVE_CUSTOM_MODEL  the model id there, e.g. ocg/deepseek-v4.1-flash

The account is an `openai/<model>` deployment with that api_base, the way KeyConnect connects an OpenAI-compatible
provider. A turn the endpoint refuses fails with its error."""

import os

import pytest
from kcstack import PROXY

TOOLS = [
    {
        "name": name,
        "description": f"Return the {name.split('_')[1]} of a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
    }
    for name in ("get_weather", "get_population")
]
PROMPTS = [
    "Use the get_weather tool for Paris. Do not answer before calling it.",
    "Now use the get_population tool for Paris.",
    "Call get_weather and get_population for Berlin, both in this one turn (two tool calls), then summarise.",
]


def tool_result(call: dict) -> dict:
    return {
        "role": "toolResult",
        "toolCallId": call["id"],
        "toolName": call["name"],
        "content": [{"type": "text", "text": f"{call['name']}({call['arguments'].get('city')}) = 42"}],
        "isError": False,
        "timestamp": 0,
    }


@pytest.fixture
def custom(kc):
    # local only: plain environment, not a conformance-live secret (that workflow runs the dedicated accounts)
    if os.environ.get("KC_CONFORMANCE_LIVE") != "1" or not os.environ.get("KC_LIVE_CUSTOM_BASE"):
        pytest.skip("local live run only (KC_CONFORMANCE_LIVE=1 and KC_LIVE_CUSTOM_BASE/_KEY/_MODEL)")
    base, key = os.environ["KC_LIVE_CUSTOM_BASE"], os.environ.get("KC_LIVE_CUSTOM_KEY", "")
    model = os.environ.get("KC_LIVE_CUSTOM_MODEL") or pytest.fail("KC_LIVE_CUSTOM_MODEL not set")
    ben = kc.user("ben", "platform")
    kc.account(
        "C", kc.id("ana"), "platform", litellm_params={"model": f"openai/{model}", "api_base": base, "api_key": key}
    )
    return {"api": "openai-responses", "baseUrl": f"{PROXY}/v1", "apiKey": kc.key(ben), "modelId": kc.model}


def test_pi_three_turns_with_reasoning_and_tools(custom, pi_client, kc):
    options = {"reasoningEffort": "low", "sessionId": f"live-{kc.tag}"}
    messages: list[dict] = []
    calls_seen: list[int] = []
    for turn, prompt in enumerate(PROMPTS, 1):
        messages.append({"role": "user", "content": prompt, "timestamp": 0})
        for _ in range(4):  # tool round trips within the turn
            m = pi_client(**custom, context={"messages": messages, "tools": TOOLS}, reasoning=True, options=options)
            assert m["stopReason"] != "error", f"turn {turn}: the endpoint refused: {m.get('errorMessage')}"
            messages.append(m)
            calls = [c for c in m["content"] if c["type"] == "toolCall"]
            if not calls:
                break
            calls_seen.append(len(calls))
            messages.extend(tool_result(c) for c in calls)
        text = "".join(c.get("text", "") for c in messages[-1]["content"] if c["type"] == "text")
        assert text.strip(), f"turn {turn}: no final text: {messages[-1]}"
    assert calls_seen and calls_seen[0] >= 1, "the model never called a tool"
    assert max(calls_seen) >= 2 or len(calls_seen) >= 3, f"turn 3: no parallel or follow-up calls: {calls_seen}"


def test_pi_plain_streamed_answer(custom, pi_client):
    m = pi_client(
        **custom, context={"messages": [{"role": "user", "content": "Reply with the word pong.", "timestamp": 0}]}
    )
    assert m["stopReason"] != "error", m.get("errorMessage")
    text = "".join(c.get("text", "") for c in m["content"] if c["type"] == "text")
    assert "pong" in text.lower(), m
    assert m["usage"]["input"] > 0 and m["usage"]["output"] > 0, m["usage"]
