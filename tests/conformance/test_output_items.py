"""Conformance (protocol-conformance "Output items never omitted", 4.19): an output item with no form in the client's
dialect ends the response with the dialect's error naming the item type instead of being dropped. `/v1/messages`
to an `openai/*` deployment goes upstream as OpenAI Responses (LiteLLM's Messages -> Responses adapter), so the
fake provider streams Responses items; `image_generation_call` has no Anthropic Messages form."""

import json

import httpx
import pytest
from kcstack import LITELLM
from streams import responses_sse

URL = LITELLM["a"]
ITEMS = [
    {
        "type": "message",
        "id": "msg_1",
        "status": "completed",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "first", "annotations": []}],
    },
    {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "lookup", "arguments": "{}"},
    {"type": "image_generation_call", "id": "ig_1", "status": "completed", "result": "aGVsbG8="},
]
HEADERS = {"anthropic-version": "2023-06-01"}


def messages_stream(key: str, model: str) -> list[tuple[str, dict]]:
    body = {"model": model, "max_tokens": 50, "stream": True, "messages": [{"role": "user", "content": "draw"}]}
    events, name = [], ""
    with httpx.stream("POST", f"{URL}/v1/messages", headers={"x-api-key": key, **HEADERS}, json=body, timeout=60) as r:
        assert r.status_code == 200, r.read()
        for line in r.iter_lines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                events.append((name, json.loads(line[5:])))
    return events


@pytest.mark.xfail(strict=True, reason="no unrepresentable-item check in the streaming iterator hook yet (hooks/guard)")
def test_unrepresentable_item_ends_a_messages_stream_with_an_error(kc, fake):
    # 4.19 (E184): streamed /v1/messages; the provider sends 2 content items then one with no Messages form -> the
    # stream ends with `event: error` naming the item type; no `message_stop`
    ben = kc.user("ben", "platform")
    aid = kc.account("A", kc.id("ana"), "platform")
    fake.set(aid, sse=responses_sse(aid, ITEMS))
    events = messages_stream(kc.key(ben), kc.model)
    names = [n for n, _ in events]
    assert "message_stop" not in names, names
    assert names[-1] == "error", names
    assert "image_generation_call" in json.dumps(events[-1][1]), events[-1]


def test_representable_items_stream_to_message_stop(kc, fake):
    # control for 4.19: the same stream without the unrepresentable item ends normally with both blocks
    ben = kc.user("ben", "platform")
    aid = kc.account("A", kc.id("ana"), "platform")
    fake.set(aid, sse=responses_sse(aid, ITEMS[:2]))
    events = messages_stream(kc.key(ben), kc.model)
    starts = [e["content_block"]["type"] for n, e in events if n == "content_block_start"]
    assert starts == ["text", "tool_use"], events
    assert events[-1][0] == "message_stop", events
