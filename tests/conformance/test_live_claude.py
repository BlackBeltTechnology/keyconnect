"""Live conformance (protocol-conformance "Claude subscription acceptance test", 4.6): pi through KeyConnect on a
dedicated Claude Max account (OAuth `sk-ant-oat` token in `KC_LIVE_CLAUDE_OAT`), 3 turns of thinking plus tools,
turn 3 with 2 parallel tool calls. Runs only with KC_CONFORMANCE_LIVE=1 (local only, no workflow runs it). If Anthropic
rejects a turn the failure message carries its error for the risk register. Signature byte-identity is proven on
the fake provider (`test_signatures.py`); here the provider's acceptance of the replayed signatures is the check."""

from kcstack import PROXY

MODEL = "anthropic/claude-sonnet-4-5"
TOOLS = [
    {
        "name": name,
        "description": f"Return the {name.split('_')[1]} of a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
    }
    for name in ("get_weather", "get_population")
]
PROMPTS = [
    "Use get_weather for Paris.",
    "Now use get_population for Paris.",
    "Call get_weather and get_population for Berlin in parallel, in one turn.",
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


def test_pi_claude_max_three_turns_with_thinking_and_tools(kc, pi_client, live_secret):
    oat = live_secret("KC_LIVE_CLAUDE_OAT")
    ben = kc.user("ben", "platform")
    kc.account(
        "C",
        kc.id("ana"),
        "platform",
        family="anthropic",
        provider="anthropic",
        litellm_params={"model": MODEL, "api_key": oat},
    )
    run = {"api": "openai-responses", "baseUrl": f"{PROXY}/v1", "apiKey": kc.key(ben), "modelId": kc.model}
    options = {"reasoningEffort": "low", "sessionId": f"live-{kc.tag}"}
    messages: list[dict] = []
    for turn, prompt in enumerate(PROMPTS, 1):
        messages.append({"role": "user", "content": prompt, "timestamp": 0})
        while True:
            m = pi_client(**run, context={"messages": messages, "tools": TOOLS}, reasoning=True, options=options)
            assert m["stopReason"] != "error", (
                f"turn {turn}: Anthropic refused (risk register): {m.get('errorMessage')}"
            )
            messages.append(m)
            calls = [c for c in m["content"] if c["type"] == "toolCall"]
            if turn == 3 and calls:
                assert len(calls) == 2, f"turn 3 wanted 2 parallel tool calls, got {calls}"
            if not calls:
                break
            messages += [tool_result(c) for c in calls]
        assert any(c["type"] == "thinking" for x in messages if x["role"] == "assistant" for c in x["content"])
