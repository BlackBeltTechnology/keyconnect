"""L2: a Google AI Pro account (`kc_gemini_code_assist` CustomLLM) inside the real LiteLLM, routed by the
KeyConnect strategy. Chat Completions and `/v1/messages` (streamed), thinking signatures round-trip (D2)."""

import json

import httpx
from kcstack import LITELLM

URL = LITELLM["a"]
FAKE_BASE = "http://fake-provider:9000"


def gemini_account(kc, owner: str, group: str) -> str:
    params = {
        "model": "kc_gemini_code_assist/{aid}",
        "custom_llm_provider": "kc_gemini_code_assist",
        "api_base": FAKE_BASE,
        "api_key": "ya29.fake",
        "extra_body": {"project": "proj-kc"},
    }
    return kc.account("G", owner, group, litellm_params=params, provider="gemini", family="google")


def code_assist_calls(fake) -> list[dict]:
    return [r for r in fake.requests() if r["path"].startswith("/v1internal:")]


def test_chat_completion_through_code_assist(kc, fake):
    me = kc.user("me", "g")
    aid = gemini_account(kc, me, "g")
    r = httpx.post(
        f"{URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {kc.key(me)}"},
        json={"model": kc.model, "messages": [{"role": "user", "content": "hi"}]},
        timeout=60,
    )
    assert r.status_code == 200, r.text
    msg = r.json()["choices"][0]["message"]
    assert msg["content"] == "fake answer" and msg.get("reasoning_content") == "thinking"
    (call,) = code_assist_calls(fake)
    assert call["path"] == "/v1internal:generateContent"
    assert call["headers"]["authorization"] == "Bearer ya29.fake"
    assert call["body"]["model"] == aid and call["body"]["project"] == "proj-kc"
    assert call["body"]["request"]["contents"][0]["parts"] == [{"text": "hi"}]


def test_messages_stream_keeps_and_returns_the_signature(kc, fake):
    me = kc.user("me", "g")
    aid = gemini_account(kc, me, "g")
    headers = {"x-api-key": kc.key(me), "anthropic-version": "2023-06-01"}
    body = {"model": kc.model, "max_tokens": 100, "stream": True, "messages": [{"role": "user", "content": "hi"}]}
    blocks: dict[int, dict] = {}
    with httpx.stream("POST", f"{URL}/v1/messages", headers=headers, json=body, timeout=60) as r:
        assert r.status_code == 200, r.read()
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            e = json.loads(line[5:])
            if e["type"] == "content_block_start":
                blocks[e["index"]] = dict(e["content_block"])
            elif e["type"] == "content_block_delta":
                d, b = e["delta"], blocks[e["index"]]
                for k in ("thinking", "signature", "text"):
                    key = "text" if d["type"] == "text_delta" else k
                    if k in d:
                        b[key] = b.get(key, "") + d[k]
    content = [blocks[i] for i in sorted(blocks)]
    assert content[0] == {"type": "thinking", "thinking": "thinking", "signature": f"SIG-{aid}"}
    assert content[1]["text"] == "fake answer"
    follow = {**body, "stream": False}
    follow["messages"] = [
        *body["messages"],
        {"role": "assistant", "content": content},
        {"role": "user", "content": "go"},
    ]
    r = httpx.post(f"{URL}/v1/messages", headers=headers, json=follow, timeout=60)
    assert r.status_code == 200, r.text
    sent = code_assist_calls(fake)[-1]["body"]["request"]["contents"]
    model_parts = next(c for c in sent if c["role"] == "model")["parts"]
    assert any(p.get("thoughtSignature") == f"SIG-{aid}" for p in model_parts), model_parts
