"""Conformance (protocol-conformance): one `openai-responses` registration for every family (4.8), chat completions
as the fallback (4.13), reasoning carried for non-Claude families (4.14). pi's own client (pi-ai) drives the
Responses runs; each family's account is a LiteLLM deployment of that provider whose api_base is the fake provider
(Gemini: the Code Assist CustomLLM `kc_gemini_code_assist`, which the fake serves under `/v1internal:*`)."""

import json
from collections.abc import Callable

import httpx
import pytest
from kcstack import LITELLM, PROXY, wait_until
from streams import chat_sse, claude_answer, claude_sse, responses_sse, responses_text
from test_passthrough import FAKE_ROOT, claude

URL = LITELLM["a"]
TOOLS = [{"name": "lookup", "description": "Look a thing up.", "parameters": {"type": "object", "properties": {}}}]
CALL = ("call_1", "lookup")
TOOL_USE = {"type": "tool_use", "id": CALL[0], "name": CALL[1], "input": {}}


def openai_family(kc, fake) -> tuple[str, list[dict] | None]:
    aid = kc.account("A", kc.id("ana"), "platform")
    call = {"type": "function_call", "id": "fc_1", "call_id": CALL[0], "name": CALL[1], "arguments": "{}"}
    return aid, responses_sse(aid, [call])


def claude_family(kc, fake) -> tuple[str, list[dict] | None]:
    aid = claude(kc)
    return aid, claude_sse([{"type": "tool_use", "id": CALL[0], "name": CALL[1], "input": {}}])


def gemini_family(kc, fake) -> tuple[str, list[dict] | None]:
    params = {
        "model": "kc_gemini_code_assist/{aid}",
        "custom_llm_provider": "kc_gemini_code_assist",
        "api_base": FAKE_ROOT,
        "api_key": "ya29.fake",
        "extra_body": {"project": "proj-kc"},
    }
    aid = kc.account("G", kc.id("ana"), "platform", litellm_params=params, provider="gemini", family="google")
    return aid, None  # the fake's Code Assist answers thought + text only: turn 2's tool call is pi-authored


def chat_family(provider: str, family: str, model: str = "{aid}") -> Callable:
    """An OpenAI-compatible chat family; `model` is the upstream model (default: the account id; a real id makes
    LiteLLM's model map apply, e.g. `supports_reasoning`). Returns (upstream model, turn-1 stream)."""

    def make(kc, fake) -> tuple[str, list[dict] | None]:
        params = {"model": f"{provider}/{model}", "api_base": f"{FAKE_ROOT}/v1", "api_key": "fake"}
        aid = kc.account(provider, kc.id("ana"), "platform", litellm_params=params, provider=provider, family=family)
        up = model.format(aid=aid)
        return up, chat_sse(up, reasoning="I should look it up.", call=CALL)

    return make


def kimi_reasoning(n: int) -> dict:
    return {
        "type": "reasoning",
        "id": f"rs_{n}",
        "summary": [{"type": "summary_text", "text": f"thought {n}"}],
        "encrypted_content": f"enc-{n}",
    }


KIMI = "kimi-k2.6"


def reasoning_on(replica: str, kc, dep: str) -> bool:
    """The replica routes the deployment with its model_info (replicas sync deployments from the database)."""
    r = httpx.get(f"{replica}/model/info", headers=dict(kc.admin.headers), params={"litellm_model_id": dep}, timeout=10)
    data = (r.json().get("data") or []) if r.status_code == 200 else []
    return any((d.get("model_info") or {}).get("supports_reasoning") is True for d in data)


def kimi_family(kc, fake) -> tuple[str, list[dict] | None]:
    """Kimi For Coding as the provider definition deploys it (accounts/providers/kimi.json): `openai/<id>` at Kimi's
    OpenAI-compatible base, so Responses goes upstream natively. The deployment's `model_info.supports_reasoning`
    carries the catalog's flag: without it LiteLLM finds no `supports_reasoning` for `openai/<id>` and refuses every
    pi request of a reasoning model (`base_model` does not help; see the build log, "For WP-accounts")."""
    params = {"model": f"openai/{KIMI}", "api_base": f"{FAKE_ROOT}/v1", "api_key": "fake"}
    aid = kc.account("K", kc.id("ana"), "platform", litellm_params=params, provider="kimi", family="moonshot")
    dep = f"dep-{aid}"
    kc.admin.post("/model/delete", json={"id": dep}).raise_for_status()
    info = {"id": dep, "supports_reasoning": True}
    kc.admin.post(
        "/model/new", json={"model_name": kc.model, "litellm_params": params, "model_info": info}
    ).raise_for_status()
    assert wait_until(lambda: all(reasoning_on(r, kc, dep) for r in LITELLM.values()), timeout=60, interval=1)
    call = {"type": "function_call", "id": "fc_1", "call_id": CALL[0], "name": CALL[1], "arguments": "{}"}
    return KIMI, responses_sse(KIMI, [kimi_reasoning(0), call])


def glm_family(kc, fake) -> tuple[str, list[dict] | None]:
    # GLM Coding Plan as deployed (accounts/providers/zai_glm.json): `anthropic/*` at Z.ai's Anthropic endpoint
    params = {"model": "anthropic/{aid}", "api_base": FAKE_ROOT, "api_key": "fake"}
    aid = kc.account("Z", kc.id("ana"), "platform", litellm_params=params, provider="zai", family="zai")
    return aid, claude_sse([{"type": "tool_use", "id": CALL[0], "name": CALL[1], "input": {}}])


# Deployments as the provider definitions write them (server/api/.../accounts/providers/*.json)
FAMILIES = {
    "claude": claude_family,
    "openai": openai_family,
    "gemini": gemini_family,
    "deepseek": chat_family("deepseek", "deepseek"),
    "kimi": kimi_family,
    "glm": glm_family,
}


def text_stream(name: str, aid: str) -> list[dict] | None:
    if name in ("openai", "kimi"):
        return responses_sse(aid, [responses_text("done")])
    if name in ("claude", "glm"):
        return claude_sse([{"type": "text", "text": "done"}], stop="end_turn")
    if name == "gemini":
        return None
    return chat_sse(aid, text="done")


def tool_call_message(model: str, usage: dict) -> dict:
    """A pi assistant message with one tool call (Gemini's turn 1 stand-in)."""
    return {
        "role": "assistant",
        "content": [{"type": "toolCall", "id": f"{CALL[0]}|fc_1", "name": CALL[1], "arguments": {}}],
        "api": "openai-responses",
        "provider": "keyconnect",
        "model": model,
        "usage": usage,
        "stopReason": "toolUse",
        "timestamp": 1,
    }


def tool_result(call_id: str) -> dict:
    return {
        "role": "toolResult",
        "toolCallId": call_id,
        "toolName": CALL[1],
        "content": [{"type": "text", "text": "r1"}],
        "isError": False,
        "timestamp": 2,
    }


@pytest.mark.parametrize("name", list(FAMILIES))
def test_one_openai_responses_entry_answers_every_family(kc, fake, pi_client, name):
    # 4.8 (E173): pi registered as openai-responses at <server>/v1; a 2-turn tool conversation per family through
    # that one provider entry -> both turns answered (HTTP 200: pi reports no error)
    ben = kc.user("ben", "platform")
    aid, first = FAMILIES[name](kc, fake)
    if first is not None:
        fake.set(aid, sse=first)
    run = {"api": "openai-responses", "baseUrl": f"{PROXY}/v1", "apiKey": kc.key(ben), "modelId": kc.model}
    user = {"role": "user", "content": "Look it up.", "timestamp": 0}
    context = {"systemPrompt": "Be brief.", "messages": [user], "tools": TOOLS}

    one = pi_client(**run, context=context)
    assert one["stopReason"] != "error", one
    if name != "gemini":
        assert one["stopReason"] == "toolUse", one
    assistant = one if name != "gemini" else tool_call_message(kc.model, one["usage"])
    (call,) = [c for c in assistant["content"] if c["type"] == "toolCall"]
    fake.set(aid, sse=text_stream(name, aid))
    context["messages"] += [assistant, tool_result(call["id"])]

    two = pi_client(**run, context=context)
    assert two["stopReason"] == "stop", two
    assert any(c["type"] == "text" and c["text"] for c in two["content"]), two
    assert "r1" in json.dumps(fake.requests()[-1]["body"]), fake.requests()[-1]


def _chat(key: str, body: dict) -> httpx.Response:
    return httpx.post(f"{URL}/v1/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60)


def test_gemini_three_tool_turns_over_chat_completions(kc, fake):
    # 4.13 (E178): Gemini, 3-turn tool conversation over /v1/chat/completions -> all 3 turns HTTP 200, the tool
    # calls and results reach Gemini as functionCall / functionResponse parts
    ben = kc.user("ben", "platform")
    gemini_family(kc, fake)
    key = kc.key(ben)
    tools = [{"type": "function", "function": {"name": CALL[1], "parameters": {"type": "object", "properties": {}}}}]
    messages: list[dict] = [{"role": "user", "content": "Look it up."}]
    for turn in range(3):
        r = _chat(key, {"model": kc.model, "messages": messages, "tools": tools})
        assert r.status_code == 200, (turn, r.text)
        answer = r.json()["choices"][0]["message"]
        call = {"id": f"call_{turn}", "type": "function", "function": {"name": CALL[1], "arguments": "{}"}}
        messages += [
            {"role": "assistant", "content": answer["content"], "tool_calls": [call]},
            {"role": "tool", "tool_call_id": f"call_{turn}", "content": f"r{turn}"},
        ]
    contents = fake.requests()[-1]["body"]["request"]["contents"]
    parts = [p for c in contents for p in c["parts"]]
    # turn 3 carries turns 1-2's calls and results; the Code Assist CustomLLM writes snake_case part keys
    # (both spellings are valid protobuf JSON)
    assert [p["function_call"]["name"] for p in parts if "function_call" in p] == [CALL[1]] * 2, contents
    results = [p["function_response"]["response"] for p in parts if "function_response" in p]
    assert results == [{"content": f"r{n}"} for n in range(2)], contents


def test_claude_chat_tool_turn_without_thinking_blocks_gets_the_provider_error(kc, fake):
    # 4.13 spec ("Chat completions as a documented fallback"): Claude thinking + tools over chat completions; the
    # client drops thinking_blocks -> Anthropic's error reaches the client unchanged; replaying them -> accepted
    ben = kc.user("ben", "platform")
    # a real model id: LiteLLM's model map marks it as a thinking model (an unknown id gets `thinking` refused)
    claude(kc, model=(c := "claude-sonnet-4-5"))
    key = kc.key(ben)
    sig = "EqQBCkgIBhABGAIiQ" + "z" * 40
    fake.set(c, body=claude_answer([{"type": "thinking", "thinking": "plan", "signature": sig}, {**TOOL_USE}]))
    tools = [{"type": "function", "function": {"name": CALL[1], "parameters": {"type": "object", "properties": {}}}}]
    base = {"model": kc.model, "tools": tools, "thinking": {"type": "enabled", "budget_tokens": 1024}}
    first = [{"role": "user", "content": "Look it up."}]
    r = _chat(key, {**base, "messages": first})
    assert r.status_code == 200, r.text
    answer = r.json()["choices"][0]["message"]
    assert answer["thinking_blocks"][0]["signature"] == sig, answer
    result = {"role": "tool", "tool_call_id": CALL[0], "content": "r1"}
    err = "messages.1.content.0.type: Expected `thinking` or `redacted_thinking`, but found `tool_use`."
    fake.set(c, status=400, body={"type": "error", "error": {"type": "invalid_request_error", "message": err}})
    bare = {"role": "assistant", "content": None, "tool_calls": answer["tool_calls"]}
    r = _chat(key, {**base, "messages": [*first, bare, result]})
    assert r.status_code == 400 and err in r.text, r.text
    fake.set(c, body=claude_answer([{"type": "text", "text": "done"}], stop="end_turn"))
    r = _chat(key, {**base, "messages": [*first, {**bare, "thinking_blocks": answer["thinking_blocks"]}, result]})
    assert r.status_code == 200, r.text
    sent = fake.requests()[-1]["body"]["messages"][1]["content"]
    assert sent[0] == {"type": "thinking", "thinking": "plan", "signature": sig}, sent


def test_deepseek_reasoning_carried_on_the_answering_message(kc, fake, pi_client):
    # spec "Reasoning carried for non-Claude families" (DeepSeek scenario; the 4.14 check on the bridged path):
    # deepseek/* is a Chat provider, so LiteLLM's Responses bridge must merge the previous reasoning onto the
    # answering assistant message as `reasoning_content` in turns 2 and 3
    ben = kc.user("ben", "platform")
    aid, _ = chat_family("deepseek", "deepseek", "deepseek-reasoner")(kc, fake)
    run = {"api": "openai-responses", "baseUrl": f"{PROXY}/v1", "apiKey": kc.key(ben), "modelId": kc.model}
    context: dict = {"messages": [{"role": "user", "content": "Look it up.", "timestamp": 0}], "tools": TOOLS}
    for turn in range(3):
        fake.set(aid, sse=chat_sse(aid, reasoning=f"thought {turn}", call=(f"call_{turn}", CALL[1])))
        message = pi_client(**run, context=context, reasoning=True)
        assert message["stopReason"] == "toolUse", (turn, message)
        (call,) = [c for c in message["content"] if c["type"] == "toolCall"]
        context["messages"] += [message, tool_result(call["id"])]
        if turn:
            sent = fake.requests()[-1]["body"]["messages"]
            answering = [m for m in sent if m["role"] == "assistant"]
            assert [m.get("reasoning_content") for m in answering] == [f"thought {n}" for n in range(turn)], sent


def test_kimi_reasoning_carried_with_the_answering_call(kc, fake, pi_client):
    # 4.14 (E179): Kimi reasoning model, 3-turn thinking + tool over openai-responses -> each turn answered;
    # upstream turns 2 and 3 carry every previous reasoning item (byte-identical) right before the call it answered
    ben = kc.user("ben", "platform")
    aid, _ = kimi_family(kc, fake)
    run = {"api": "openai-responses", "baseUrl": f"{PROXY}/v1", "apiKey": kc.key(ben), "modelId": kc.model}
    context: dict = {"messages": [{"role": "user", "content": "Look it up.", "timestamp": 0}], "tools": TOOLS}
    for turn in range(3):
        call = {"type": "function_call", "id": f"fc_{turn}", "call_id": f"call_{turn}", "name": CALL[1]}
        fake.set(aid, sse=responses_sse(aid, [kimi_reasoning(turn), {**call, "arguments": "{}"}]))
        message = pi_client(**run, context=context, reasoning=True, options={"reasoningEffort": "low"})
        assert message["stopReason"] == "toolUse", (turn, message)
        (tc,) = [c for c in message["content"] if c["type"] == "toolCall"]
        context["messages"] += [message, tool_result(tc["id"])]
        if turn:
            sent = fake.requests()[-1]["body"]["input"]
            reasoning = [i for i in sent if i.get("type") == "reasoning"]
            assert [r["encrypted_content"] for r in reasoning] == [f"enc-{n}" for n in range(turn)], sent
            for n in range(turn):
                at = next(k for k, i in enumerate(sent) if i.get("type") == "reasoning" and i["id"] == f"rs_{n}")
                assert sent[at + 1].get("call_id") == f"call_{n}", sent
