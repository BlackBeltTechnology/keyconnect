"""Conformance (protocol-conformance): what the client sends reaches the provider unchanged, and what the provider
rejects reaches the client unchanged. KeyConnect keys (`kc` world) against the fake provider; Claude accounts are
LiteLLM `anthropic/*` deployments whose api_base is the fake (`/v1/messages`)."""

import copy

import httpx
import pytest
from kcstack import LITELLM

URL = LITELLM["a"]
FAKE_ROOT = "http://fake-provider:9000"
SIG = "EqQBCkgIBhABGAIiQ" + "A" * 60 + "sig=="


def post(path: str, key: str, body: dict, **headers) -> httpx.Response:
    return httpx.post(f"{URL}{path}", headers={"Authorization": f"Bearer {key}", **headers}, json=body, timeout=60)


def claude(kc, name: str = "C", model: str = "{aid}") -> str:
    """A Claude account; `model` is the upstream model (default: the account id)."""
    owner = kc.id("ana")
    return kc.account(
        name,
        owner,
        "platform",
        family="anthropic",
        provider="anthropic",
        litellm_params={"model": f"anthropic/{model}", "api_base": FAKE_ROOT, "api_key": "fake"},
    )


def upstream(fake, path: str) -> list[dict]:
    return [r["body"] for r in fake.requests() if r["path"] == path]


def test_no_prompt_rewriting(kc, fake):
    # 4.4 (E169): system message at index 3 between user turns, 2 tool results -> upstream messages identical
    ben = kc.user("ben", "platform")
    kc.account("A", kc.id("ana"), "platform")
    calls = [
        {"id": f"call_{i}", "type": "function", "function": {"name": "lookup", "arguments": f'{{"q": "{i}"}}'}}
        for i in (1, 2)
    ]
    messages = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "second"},
        {"role": "system", "content": "mid-conversation instruction"},
        {"role": "assistant", "content": None, "tool_calls": calls},
        {"role": "tool", "tool_call_id": "call_1", "content": "result one"},
        {"role": "tool", "tool_call_id": "call_2", "content": "result two"},
    ]
    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
    r = post("/v1/chat/completions", kc.key(ben), {"model": kc.model, "messages": messages, "tools": tools})
    assert r.status_code == 200, r.text
    (body,) = upstream(fake, "/v1/chat/completions")
    # LiteLLM omits a null `content` next to `tool_calls` (same meaning); nothing else may differ
    assert body["messages"] == [{k: v for k, v in m.items() if v is not None} for m in messages]


@pytest.mark.parametrize(("status", "message"), [(413, "request too large: 9 MB"), (422, "unprocessable: bad item")])
def test_provider_rejections_passed_through(kc, fake, status, message):
    # 4.7 (E172): 413 and 422 reach the client unmapped with their messages; 1 upstream call each
    ben = kc.user("ben", "platform")
    a = kc.account("A", kc.id("ana"), "platform")
    kc.account("B", kc.id("kenji"), "platform", used_pct=30.0)
    fake.set(a, status=status, body={"error": {"message": message, "type": "invalid_request_error"}})
    r = post("/v1/chat/completions", kc.key(ben), {"model": kc.model, "messages": [{"role": "user", "content": "x"}]})
    assert r.status_code == status, r.text
    assert message in r.text
    assert len(fake.requests()) == 1


def _thinking_turn(thinking_block: dict) -> dict:
    return {
        "max_tokens": 1024,
        "thinking": {"type": "enabled", "budget_tokens": 512},
        "messages": [
            {"role": "user", "content": "q1"},
            {"role": "assistant", "content": [thinking_block, {"type": "text", "text": "a1"}]},
            {"role": "user", "content": "q2"},
        ],
    }


def test_truncated_signature_forwarded_and_rejection_passed_through(kc, fake):
    # 4.10 (E175): a damaged signature is forwarded byte-identical, never repaired or stripped (LiteLLM's own
    # strip-and-resend retry is off: keyconnect_plugin.thinking_guard); provider status + message back, 1 call
    ben = kc.user("ben", "platform")
    c = claude(kc)
    bad = SIG[:-4]
    fake.set(
        c,
        status=400,
        body={"type": "error", "error": {"type": "invalid_request_error", "message": "Invalid signature in thinking"}},
    )
    body = {"model": kc.model, **_thinking_turn({"type": "thinking", "thinking": "plan", "signature": bad})}
    r = post("/v1/messages", kc.key(ben), body, **{"anthropic-version": "2023-06-01"})
    assert r.status_code == 400, r.text
    assert "Invalid signature in thinking" in r.text
    (sent,) = upstream(fake, "/v1/messages")
    assert sent["messages"][1]["content"][0] == {"type": "thinking", "thinking": "plan", "signature": bad}


def test_redacted_thinking_forwarded_byte_identical(kc, fake):
    # 4.12 (E177): Claude Code turn with a redacted_thinking block via /v1/messages -> data identical, accepted
    ben = kc.user("ben", "platform")
    claude(kc)
    block = {"type": "redacted_thinking", "data": "EmwKAhgBEgy3va3pzix/LafPsn4aDFIT2Xlxh0L5L8rLVyIw" + "x" * 40}
    body = {"model": kc.model, **_thinking_turn(block)}
    sent_copy = copy.deepcopy(body)
    r = post("/v1/messages", kc.key(ben), body, **{"anthropic-version": "2023-06-01"})
    assert r.status_code == 200, r.text
    (sent,) = upstream(fake, "/v1/messages")
    assert sent["messages"] == sent_copy["messages"]


def test_no_parameter_dropping(kc, fake):
    # 4.15 (E180): logit_bias to Claude -> 400 naming it, 0 upstream calls; temperature forwarded unchanged
    ben = kc.user("ben", "platform")
    claude(kc)
    key = kc.key(ben)
    base = {"model": kc.model, "messages": [{"role": "user", "content": "x"}]}
    r = post("/v1/chat/completions", key, {**base, "logit_bias": {"50256": -100}})
    assert r.status_code == 400, r.text
    assert "logit_bias" in r.text
    assert fake.requests() == []
    r = post("/v1/chat/completions", key, {**base, "temperature": 0.37})
    assert r.status_code == 200, r.text
    (sent,) = upstream(fake, "/v1/messages")
    assert sent["temperature"] == 0.37
    # store: false is on the ignorable-fields allowlist (Chat -> Claude: popped, logged at debug) -> 200
    r = post("/v1/chat/completions", key, {**base, "store": False})
    assert r.status_code == 200, r.text
    assert "store" not in upstream(fake, "/v1/messages")[-1]


@pytest.mark.parametrize("bad", ["input_audio", "foo_bar"])
def test_unsupported_input_type_refused_with_zero_upstream_calls(kc, fake, bad):
    # 4.17 (E182): Responses input of 5 items, item 4 content input_audio (unsupported by Claude) / foo_bar -> 400
    ben = kc.user("ben", "platform")
    claude(kc)
    msg = {"role": "user", "content": [{"type": "input_text", "text": "hi"}]}
    items = [msg, msg, msg, {"role": "user", "content": [{"type": bad, "data": "x"}]}, msg]
    r = post("/v1/responses", kc.key(ben), {"model": kc.model, "input": items})
    assert r.status_code == 400, r.text
    assert bad in r.text
    assert fake.requests() == []


def _item(t: str, **kw) -> dict:
    return {"type": t, "id": f"{t}_1", **kw}


# One sample per Responses input item type of the dialect schema (schema coverage meta-test, 4.22).
# Tool-call item ids carry OpenAI's own prefixes (fc_, ctc_, tsc_, tso_): LiteLLM strips a foreign-prefixed id on
# openai/azure (the provider would refuse it), see docs/build-log/WP-gateway.md run 7.
NATIVE_SHAPES: dict[str, dict] = {
    "message": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]},
    "item_reference": {"type": "item_reference", "id": "msg_1"},
    "function_call": {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "f", "arguments": "{}"},
    "function_call_output": {"type": "function_call_output", "call_id": "c1", "output": "ok"},
    "reasoning": _item("reasoning", summary=[], encrypted_content="enc"),
    "computer_call": _item("computer_call", call_id="c2", action={"type": "screenshot"}, status="completed"),
    "computer_call_output": {"type": "computer_call_output", "call_id": "c2", "output": {"type": "x"}},
    "web_search_call": _item("web_search_call", status="completed", action={"type": "search", "query": "q"}),
    "file_search_call": _item("file_search_call", queries=["q"], status="completed"),
    "local_shell_call": _item("local_shell_call", call_id="c3", action={"type": "exec", "command": ["ls"]}),
    "local_shell_call_output": _item("local_shell_call_output", output="ok"),
    "shell_call": _item("shell_call", call_id="c4", action={"commands": ["ls"]}),
    "shell_call_output": {"type": "shell_call_output", "call_id": "c4", "output": []},
    "apply_patch_call": _item("apply_patch_call", call_id="c5", operation={"type": "delete_file", "path": "a"}),
    "apply_patch_call_output": {"type": "apply_patch_call_output", "call_id": "c5", "status": "completed"},
    "mcp_call": _item("mcp_call", server_label="s", name="t", arguments="{}"),
    "mcp_list_tools": _item("mcp_list_tools", server_label="s", tools=[]),
    "mcp_approval_request": _item("mcp_approval_request", server_label="s", name="t", arguments="{}"),
    "mcp_approval_response": {"type": "mcp_approval_response", "approval_request_id": "a1", "approve": True},
    "image_generation_call": _item("image_generation_call", status="completed", result=None),
    "code_interpreter_call": _item("code_interpreter_call", code="1", container_id="k", status="completed"),
    "custom_tool_call": {"type": "custom_tool_call", "id": "ctc_1", "call_id": "c6", "name": "t", "input": "x"},
    "custom_tool_call_output": {"type": "custom_tool_call_output", "call_id": "c6", "output": "ok"},
    "tool_search_call": {"type": "tool_search_call", "id": "tsc_1", "call_id": "c7", "arguments": {}},
    "tool_search_output": {"type": "tool_search_output", "id": "tso_1", "call_id": "c7", "tools": []},
    "additional_tools": _item("additional_tools", tools=[]),
    "compaction": _item("compaction", encrypted_content="enc"),
    "compaction_trigger": {"type": "compaction_trigger"},
    "configuration_update": _item("configuration_update"),
    "program": _item("program", call_id="c8"),
    "program_output": {"type": "program_output", "call_id": "c8", "output": "ok"},
}
BRIDGED_SHAPES = dict(NATIVE_SHAPES)


def test_native_input_items_reach_the_provider_unchanged(kc, fake):
    # 4.22: native family (openai/*): every schema item type is forwarded as sent
    ben = kc.user("ben", "platform")
    kc.account("A", kc.id("ana"), "platform")
    for t, item in NATIVE_SHAPES.items():
        r = post("/v1/responses", kc.key(ben), {"model": kc.model, "input": [{"role": "user", "content": "q"}, item]})
        assert r.status_code == 200, (t, r.text)
        assert upstream(fake, "/v1/responses")[-1]["input"][-1] == item, t


def test_unbridged_input_items_refused_with_zero_upstream_calls(kc, fake):
    # 4.22 / 4.17: bridged family (Claude): every type outside the bridge -> 400 naming it, nothing sent
    ben = kc.user("ben", "platform")
    claude(kc)
    for t, item in BRIDGED_SHAPES.items():
        if t in ("message", "function_call", "function_call_output", "reasoning"):
            continue
        r = post("/v1/responses", kc.key(ben), {"model": kc.model, "input": [{"role": "user", "content": "q"}, item]})
        assert r.status_code == 400 and t in r.text, (t, r.text)
    assert fake.requests() == []


def test_bridged_items_carried_to_claude(kc, fake):
    # 4.22: message, reasoning (signed thinking), function_call and function_call_output cross the Responses bridge
    ben = kc.user("ben", "platform")
    c = claude(kc)
    tool = {"type": "function", "name": "lookup", "parameters": {"type": "object", "properties": {}}}
    fake.set(
        c,
        body={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude",
            "content": [
                {"type": "thinking", "thinking": "plan", "signature": SIG},
                {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {}},
            ],
            "stop_reason": "tool_use",
            "usage": {"input_tokens": 5, "output_tokens": 5},
        },
    )
    turn1 = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "q1"}]}]
    body = {"model": kc.model, "input": turn1, "tools": [tool]}
    body["include"] = ["reasoning.encrypted_content"]
    r = post("/v1/responses", kc.key(ben), body)
    assert r.status_code == 200, r.text
    out = r.json()["output"]
    assert {o["type"] for o in out} >= {"reasoning", "function_call"}, out
    fake.set(c, body={**fake_text_answer()})
    replay = [*turn1, *out, {"type": "function_call_output", "call_id": "toolu_1", "output": "r1"}]
    r = post("/v1/responses", kc.key(ben), {**body, "input": replay})
    assert r.status_code == 200, r.text
    sent = upstream(fake, "/v1/messages")[-1]["messages"]
    assistant = next(m for m in sent if m["role"] == "assistant")["content"]
    assert {"type": "thinking", "thinking": "plan", "signature": SIG} in assistant
    assert any(b.get("type") == "tool_use" and b.get("id") == "toolu_1" for b in assistant)
    results = [b for m in sent if m["role"] == "user" and isinstance(m["content"], list) for b in m["content"]]
    assert any(b.get("type") == "tool_result" and b.get("tool_use_id") == "toolu_1" for b in results)


def fake_text_answer() -> dict:
    return {
        "id": "msg_2",
        "type": "message",
        "role": "assistant",
        "model": "claude",
        "content": [{"type": "text", "text": "done"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 5, "output_tokens": 5},
    }
