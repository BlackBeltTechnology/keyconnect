"""Spikes 2.6 + 2.7: what pi-ai 1.5.2 sends per dialect (conversation keys, top-level fields) and which of those
fields LiteLLM 1.109.1 (drop_params: false) forwards unchanged to the provider.

pi is driven through tests/conformance/pi_client.mjs twice per scenario: once straight at the fake provider
(= pi's raw request) and once through Caddy -> LiteLLM -> fake provider (= what the provider receives).
Captures are written to tests/spikes/protocol/captures/.
"""

import json
import pathlib

import pytest
from kcstack import FAKE, PROXY

pytestmark = pytest.mark.spike

SSE = json.loads((pathlib.Path(__file__).parents[2] / "conformance/fixtures/openai-responses-text.json").read_text())
SESSION = "pi-session-0b7c2d4e-1111-4222-8333-944455556666"
TOOL = {
    "name": "get_time",
    "description": "Current time",
    "parameters": {"type": "object", "properties": {"tz": {"type": "string"}}, "required": ["tz"]},
}
CONTEXT = {
    "systemPrompt": "Be brief.",
    "messages": [{"role": "user", "content": "Say hello.", "timestamp": 0}],
    "tools": [TOOL],
}
# Options the pi coding agent passes on every turn (sessionId = pi session id) plus the dialect's thinking switch.
SCENARIOS = {
    "openai-responses": [
        ("plain", False, {"sessionId": SESSION, "maxTokens": 256}),
        (
            "reasoning",
            True,
            {"sessionId": SESSION, "maxTokens": 2048, "reasoningEffort": "medium", "toolChoice": "auto"},
        ),
        ("temp-nosession", False, {"maxTokens": 256, "temperature": 0.2}),
    ],
    "openai-completions": [
        ("plain", False, {"sessionId": SESSION, "maxTokens": 256}),
        (
            "reasoning",
            True,
            {"sessionId": SESSION, "maxTokens": 2048, "reasoningEffort": "medium", "toolChoice": "auto"},
        ),
        ("temp-nosession", False, {"maxTokens": 256, "temperature": 0.2}),
    ],
    "anthropic-messages": [
        ("plain", False, {"sessionId": SESSION, "maxTokens": 256}),
        (
            "thinking",
            True,
            {"sessionId": SESSION, "maxTokens": 4096, "thinkingEnabled": True, "thinkingBudgetTokens": 1024},
        ),
        ("metadata-temp", False, {"maxTokens": 256, "temperature": 0.2, "metadata": {"user_id": "user-abc"}}),
    ],
}
UPSTREAM_PATH = {"openai": None, "anthropic": "/v1/messages"}
DIALECT_PATH = {
    "openai-responses": "/v1/responses",
    "openai-completions": "/v1/chat/completions",
    "anthropic-messages": "/v1/messages",
}
INTERESTING_HEADERS = (
    "session-id",
    "session_id",
    "x-session-id",
    "x-client-request-id",
    "x-session-affinity",
    "anthropic-beta",
    "user-agent",
    "anthropic-version",
    "x-stainless-helper-method",
)


def _last(fake, path=None):
    reqs = [r for r in fake.requests() if path is None or r["path"] == path]
    return reqs[-1] if reqs else None


def _hdrs(req):
    h = req["headers"]
    return {k: h[k] for k in INTERESTING_HEADERS if k in h}


def _diff(sent: dict, got: dict) -> dict:
    out = {}
    for k in sorted(set(sent) | set(got)):
        if k not in got:
            out[k] = "DROPPED"
        elif k not in sent:
            out[k] = "ADDED"
        elif sent[k] == got[k]:
            out[k] = "same"
        else:
            out[k] = "CHANGED"
    return out


TARGETS = {"openai": "openai/gpt-5.1", "anthropic": "anthropic/claude-sonnet-4-5"}


def _sse_rule(fake):
    fake.set("*", sse=[{**e, "data": json.loads(json.dumps(e["data"]))} for e in SSE["sse"]])


@pytest.mark.parametrize("api", list(SCENARIOS))
@pytest.mark.parametrize("target", list(TARGETS))
def test_pi_request_shapes(api, target, fake, pi_client, master_key, deploy, save_capture):
    deployment = deploy(TARGETS[target])
    results = {}
    for name, reasoning, options in SCENARIOS[api]:
        # 1. pi's raw request: pi -> fake provider directly.
        fake.reset()
        if api == "openai-responses":
            _sse_rule(fake)
        base_direct = f"{FAKE}/v1" if api != "anthropic-messages" else FAKE
        ok_direct, msg_direct = pi_client(
            api=api,
            baseUrl=base_direct,
            apiKey="sk-spike",
            modelId=deployment,
            reasoning=reasoning,
            context=CONTEXT,
            options=options,
        )
        raw = _last(fake, DIALECT_PATH[api])
        assert raw, f"pi sent nothing for {api}/{name}: {msg_direct}"
        # 2. through Caddy -> LiteLLM -> fake provider.
        fake.reset()
        if target == "openai" and api != "openai-completions":
            _sse_rule(fake)  # LiteLLM calls the provider's /v1/responses for these
        base_proxy = f"{PROXY}/v1" if api != "anthropic-messages" else PROXY
        ok_proxy, msg_proxy = pi_client(
            api=api,
            baseUrl=base_proxy,
            apiKey=master_key,
            modelId=deployment,
            reasoning=reasoning,
            context=CONTEXT,
            options=options,
        )
        up = _last(fake)
        results[name] = {
            "options": options,
            "target_model": TARGETS[target],
            "pi_raw": {"path": raw["path"], "headers": _hdrs(raw), "body": raw["body"]},
            "pi_ok_direct": ok_direct,
            "proxy_ok": ok_proxy,
            "proxy_result": msg_proxy
            if not ok_proxy
            else {"stopReason": msg_proxy.get("stopReason"), "errorMessage": msg_proxy.get("errorMessage")},
            "upstream": None if up is None else {"path": up["path"], "headers": _hdrs(up), "body": up["body"]},
            "top_level": None if up is None or up["path"] != raw["path"] else _diff(raw["body"], up["body"]),
            "top_level_keys_sent": sorted(raw["body"]),
            "top_level_keys_upstream": None if up is None else sorted(up["body"]),
        }
    save_capture(f"2.7-{api}-to-{target}", results)
