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


def claude(kc, name: str = "C") -> str:
    owner = kc.id("ana")
    return kc.account(
        name,
        owner,
        "platform",
        family="anthropic",
        provider="anthropic",
        litellm_params={"model": "anthropic/{aid}", "api_base": FAKE_ROOT, "api_key": "fake"},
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
