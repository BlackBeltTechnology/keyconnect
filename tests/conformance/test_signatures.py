"""Conformance (protocol-conformance): Claude's signed thinking crosses the openai-responses bridge and comes back
to Claude byte-identical and in order (4.9), also when the conversation moves to a second Claude account (4.11).
Claude accounts are LiteLLM `anthropic/*` deployments whose api_base is the fake provider (`/v1/messages`)."""

import json

import httpx
import pytest
from kcstack import LITELLM
from streams import claude_answer, claude_sse
from test_passthrough import claude, fake_text_answer, post, upstream

URL = LITELLM["a"]
SIGS = [f"EqQBCkgIBhABGAIiQ{n}" + "x" * 50 + f"/+={n}" for n in "ABC"]
THINKING = [{"type": "thinking", "thinking": f"step {i}", "signature": s} for i, s in enumerate(SIGS)]
TOOL = {"type": "function", "name": "lookup", "parameters": {"type": "object", "properties": {}}}
TOOL_USE = {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {}}


def streamed_output(key: str, body: dict) -> list[dict]:
    """POST a streamed Responses request; the output items of the final `response.completed` event."""
    final = None
    with httpx.stream(
        "POST", f"{URL}/v1/responses", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60
    ) as r:
        assert r.status_code == 200, r.read()
        for line in r.iter_lines():
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                e = json.loads(line[5:])
                if e.get("type") == "response.completed":
                    final = e["response"]["output"]
    assert final is not None, "stream ended without response.completed"
    return final


def sent_thinking(fake) -> list[dict]:
    """Thinking blocks of the assistant turn in the last request Claude received, in order."""
    sent = upstream(fake, "/v1/messages")[-1]["messages"]
    return [b for m in sent if m["role"] == "assistant" for b in m["content"] if b.get("type") == "thinking"]


def turn1(stream: bool) -> dict:
    user = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "q1"}]}]
    return {
        "input": user,
        "tools": [TOOL],
        "include": ["reasoning.encrypted_content"],
        "store": False,
        "stream": stream,
    }


def replay(body: dict, out: list[dict]) -> dict:
    result = {"type": "function_call_output", "call_id": "toolu_1", "output": "r1"}
    return {**body, "stream": False, "input": [*body["input"], *out, result]}


@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "non-streamed"])
def test_three_thinking_blocks_replayed_in_order_byte_identical(kc, fake, stream):
    # 4.9 (E174): Claude turn with 3 thinking blocks -> replay with store: false -> Claude receives the 3 blocks in
    # their original order with byte-identical signatures (streamed and non-streamed first turn)
    ben = kc.user("ben", "platform")
    c = claude(kc)
    blocks = [*THINKING, TOOL_USE]
    fake.set(c, sse=claude_sse(blocks), body=claude_answer(blocks), times=1)
    key = kc.key(ben)
    body = {"model": kc.model, **turn1(stream)}
    if stream:
        out = streamed_output(key, body)
    else:
        r = post("/v1/responses", key, body)
        assert r.status_code == 200, r.text
        out = r.json()["output"]
    assert [o["type"] for o in out].count("function_call") == 1, out
    fake.set(c, body=fake_text_answer())
    r = post("/v1/responses", key, replay(body, out))
    assert r.status_code == 200, r.text
    assert sent_thinking(fake) == THINKING


def test_signatures_follow_the_conversation_to_a_second_claude_account(kc, fake):
    # 4.11 (E176): turn 1 on Claude account A (thinking + tool call), A cooled, turn 2 routed to B -> B receives A's
    # signatures byte-identical, the client gets B's answer, exactly 1 upstream call to B
    ben = kc.user("ben", "platform")
    a = claude(kc, "A")
    b = claude(kc, "B")
    kc.cool(b, 120)
    blocks = [THINKING[0], TOOL_USE]
    fake.set(a, body=claude_answer(blocks))
    key = kc.key(ben)
    body = {"model": kc.model, **turn1(False)}
    r = post("/v1/responses", key, body)
    assert r.status_code == 200, r.text
    out = r.json()["output"]
    assert [m["body"]["model"] for m in fake.requests()] == [a]
    kc.r.delete(f"kc:cool:{b}")
    kc.cool(a, 120)
    fake.reset()
    fake.set(b, body=fake_text_answer())
    r = post("/v1/responses", key, replay(body, out))
    assert r.status_code == 200, r.text
    assert r.json()["output"][-1]["content"][0]["text"] == "done"
    assert [m["body"]["model"] for m in fake.requests()] == [b]
    assert sent_thinking(fake) == [THINKING[0]]


def test_second_account_rejection_reaches_the_client_unchanged(kc, fake):
    # 4.11 (E176), rejecting branch: B refuses A's signature -> the client gets Anthropic's error unchanged, the
    # signature was sent (not stripped), 1 upstream call to B
    ben = kc.user("ben", "platform")
    a = claude(kc, "A")
    b = claude(kc, "B")
    kc.cool(b, 120)
    fake.set(a, body=claude_answer([THINKING[0], TOOL_USE]))
    key = kc.key(ben)
    body = {"model": kc.model, **turn1(False)}
    r = post("/v1/responses", key, body)
    assert r.status_code == 200, r.text
    out = r.json()["output"]
    kc.r.delete(f"kc:cool:{b}")
    kc.cool(a, 120)
    fake.reset()
    err = {"type": "error", "error": {"type": "invalid_request_error", "message": "Invalid `signature` in `thinking`"}}
    fake.set(b, status=400, body=err)
    r = post("/v1/responses", key, replay(body, out))
    assert r.status_code == 400, r.text
    assert "Invalid `signature` in `thinking`" in r.text
    assert [m["body"]["model"] for m in fake.requests()] == [b]
    assert sent_thinking(fake) == [THINKING[0]]
