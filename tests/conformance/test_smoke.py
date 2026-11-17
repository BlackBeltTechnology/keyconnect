"""Conformance exemplar: pi's own openai-responses client -> Caddy -> LiteLLM -> fake provider replaying a
recorded stream. Asserts what pi receives and that what pi sent reached the provider intact. Copy this shape."""

import json

from kcstack import PROXY


def test_pi_openai_responses_text_round_trip(fake, fake_deployment, master_key, pi_client, recorded):
    fake.set(fake_deployment, sse=recorded("openai-responses-text.json", fake_deployment))
    context = {"systemPrompt": "Be brief.", "messages": [{"role": "user", "content": "Say hello.", "timestamp": 0}]}

    message = pi_client(
        api="openai-responses", baseUrl=f"{PROXY}/v1", apiKey=master_key, modelId=fake_deployment, context=context
    )

    assert message["stopReason"] == "stop", message
    assert [c["text"] for c in message["content"] if c["type"] == "text"] == ["Hello from the fixture."]
    assert message["usage"]["input"] == 12 and message["usage"]["output"] == 6

    upstream = [r for r in fake.requests() if r["path"] == "/v1/responses"][-1]["body"]
    texts = [
        part.get("text")
        for item in upstream["input"]
        for part in (item.get("content") or [])
        if isinstance(item.get("content"), list)
    ]
    assert "Say hello." in texts
    assert upstream.get("instructions") == "Be brief." or any(
        i.get("role") in ("system", "developer") and "Be brief." in json.dumps(i) for i in upstream["input"]
    ), upstream
