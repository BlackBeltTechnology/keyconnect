"""L2 (protocol-conformance "Output items never omitted", 4.19 beyond E184): a Responses upstream item that the
client's dialect has no form for ends the request with `keyconnect_unrepresentable_item` naming the item type,
never a response without it. The streamed `/v1/messages` case (E184) is `tests/conformance/test_output_items.py`.
"""

import json
import sys

import httpx
from kcfixtures import FAKE_INTERNAL
from kcstack import LITELLM, ROOT

sys.path.insert(0, str(ROOT / "tests/conformance"))
from streams import responses_sse

URL = LITELLM["a"]
TEXT = {
    "type": "message",
    "id": "msg_1",
    "status": "completed",
    "role": "assistant",
    "content": [{"type": "output_text", "text": "first", "annotations": []}],
}
IMAGE = {"type": "image_generation_call", "id": "ig_1", "status": "completed", "result": "aGVsbG8="}
USAGE = {
    "input_tokens": 12,
    "output_tokens": 6,
    "total_tokens": 18,
    "input_tokens_details": {"cached_tokens": 0},
    "output_tokens_details": {"reasoning_tokens": 0},
}


def whole(model: str, items: list[dict]) -> dict:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1763390000,
        "model": model,
        "status": "completed",
        "output": items,
        "usage": USAGE,
    }


def test_unrepresentable_item_without_streaming_is_an_error_object(kc, fake):
    # non-streamed /v1/messages: the client gets an error object naming the item, not an answer without it
    ben = kc.user("ben", "platform")
    aid = kc.account("A", kc.id("ana"), "platform")
    fake.set(aid, body=whole(aid, [TEXT, IMAGE]), sse=responses_sse(aid, [TEXT, IMAGE]))
    body = {"model": kc.model, "max_tokens": 50, "messages": [{"role": "user", "content": "draw"}]}
    headers = {"x-api-key": kc.key(ben), "anthropic-version": "2023-06-01"}
    r = httpx.post(f"{URL}/v1/messages", headers=headers, json=body, timeout=60)
    assert r.status_code == 502, r.text
    assert r.json()["type"] == "error" and "image_generation_call" in r.text, r.text
    assert r.headers.get("x-keyconnect-origin") == "gateway"


def test_representable_items_without_streaming_answer(kc, fake):
    ben = kc.user("ben", "platform")
    aid = kc.account("A", kc.id("ana"), "platform")
    fake.set(aid, body=whole(aid, [TEXT]), sse=responses_sse(aid, [TEXT]))
    body = {"model": kc.model, "max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]}
    headers = {"x-api-key": kc.key(ben), "anthropic-version": "2023-06-01"}
    r = httpx.post(f"{URL}/v1/messages", headers=headers, json=body, timeout=60)
    assert r.status_code == 200 and r.json()["content"][0]["text"] == "first", r.text


def test_unrepresentable_item_ends_a_chat_stream_with_an_error_chunk(kc, fake):
    # streamed /v1/chat/completions through the Responses bridge (a `responses/` deployment, like Codex-only models):
    # the last chunk is `data: {"error": {...}}`
    ben = kc.user("ben", "platform")
    bridged = {"model": "openai/responses/{aid}", "api_base": FAKE_INTERNAL, "api_key": "fake"}
    aid = kc.account("A", kc.id("ana"), "platform", litellm_params=bridged)
    sse = responses_sse(aid, [TEXT, IMAGE])
    text = {"type": "response.output_text.delta", "output_index": 0, "item_id": "msg_1", "delta": "first"}
    image_at = next(i for i, e in enumerate(sse) if e["data"].get("item", {}).get("type") == "image_generation_call")
    # text streamed first (the bridge takes text from deltas), then a pause so it reaches the client before the item
    sse = [*sse[:2], {"event": text["type"], "data": text}, *sse[2:image_at], {"sleep_ms": 1500}, *sse[image_at:]]
    fake.set(aid, sse=sse)
    body = {"model": kc.model, "stream": True, "messages": [{"role": "user", "content": "draw"}]}
    chunks = []
    with httpx.stream(
        "POST", f"{URL}/v1/chat/completions", headers={"Authorization": f"Bearer {kc.key(ben)}"}, json=body, timeout=60
    ) as r:
        assert r.status_code == 200, r.read()
        for line in r.iter_lines():
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                chunks.append(json.loads(line[5:]))
    upstream = [x["path"] for x in fake.requests() if x["body"].get("model") == aid]
    assert any("responses" in p for p in upstream), upstream  # the bridge was used
    assert any(c.get("choices") and c["choices"][0]["delta"].get("content") == "first" for c in chunks), chunks
    assert "error" in chunks[-1] and "image_generation_call" in json.dumps(chunks[-1]), chunks[-3:]
    assert not any(c.get("choices") and c["choices"][0].get("finish_reason") for c in chunks), chunks
