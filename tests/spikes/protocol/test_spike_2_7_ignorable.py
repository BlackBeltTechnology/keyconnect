"""Spike 2.7 (part 2): the ignorable-fields prototype. pi's Responses/Chat requests that LiteLLM rejects for a Claude
target under drop_params: false, replayed with the probe's pre-call hook popping the listed fields
(redis `kc:spike:strip`). Also: does /v1/messages forward Claude Code's newer top-level fields unchanged.
"""

import json

import httpx
import pytest
from kcstack import PROXY

pytestmark = pytest.mark.spike

SESSION = "pi-session-0b7c2d4e-1111-4222-8333-944455556666"
CTX = {
    "systemPrompt": "Be brief.",
    "messages": [{"role": "user", "content": "Say hello.", "timestamp": 0}],
    "tools": [
        {
            "name": "get_time",
            "description": "Current time",
            "parameters": {"type": "object", "properties": {"tz": {"type": "string"}}, "required": ["tz"]},
        }
    ],
}
CASES = {
    # (pi api, options, reasoning, fields to strip)
    "responses-reasoning": (
        "openai-responses",
        {"sessionId": SESSION, "maxTokens": 2048, "reasoningEffort": "medium"},
        True,
        ["prompt_cache_key"],
    ),
    "responses-plain": ("openai-responses", {"sessionId": SESSION, "maxTokens": 256}, False, ["prompt_cache_key"]),
    "completions-plain": ("openai-completions", {"sessionId": SESSION, "maxTokens": 256}, False, ["store"]),
    "completions-reasoning": (
        "openai-completions",
        {"sessionId": SESSION, "maxTokens": 2048, "reasoningEffort": "medium"},
        True,
        ["store"],
    ),
}


@pytest.mark.parametrize("case", list(CASES))
def test_strip_makes_claude_accept(case, fake, pi_client, probe, master_key, deploy, save_capture):
    api, opts, reasoning, strip = CASES[case]
    dep = deploy("anthropic/claude-sonnet-4-5")
    out = {}
    for label, fields in {"no-strip": [], "strip": strip}.items():
        fake.reset()
        probe.reset()
        if fields:
            probe.strip(*fields)
        ok, msg = pi_client(
            api=api,
            baseUrl=f"{PROXY}/v1",
            apiKey=master_key,
            modelId=dep,
            reasoning=reasoning,
            context=CTX,
            options=opts,
        )
        assert ok, msg
        up = [r for r in fake.requests() if r["path"] == "/v1/messages"]
        out[label] = {
            "stopReason": msg.get("stopReason"),
            "errorMessage": (msg.get("errorMessage") or "")[:300] or None,
            "upstream_keys": sorted(up[-1]["body"]) if up else None,
            "upstream_thinking": up[-1]["body"].get("thinking") if up else None,
            "popped": [e["popped"] for e in probe.events() if e["hook"] == "pre_call_strip"],
        }
    save_capture(f"2.7-strip-{case}", out)
    assert out["no-strip"]["stopReason"] == "error" and "UnsupportedParamsError" in out["no-strip"]["errorMessage"]
    assert out["strip"]["stopReason"] == "stop", out["strip"]


def test_messages_forwards_unknown_top_level_fields(fake, master_key, deploy, save_capture):
    """Claude Code sends output_config / context_management; does LiteLLM's /v1/messages pass them through?"""
    dep = deploy("anthropic/claude-sonnet-4-5")
    body = {
        "model": dep,
        "max_tokens": 64,
        "messages": [{"role": "user", "content": "hi"}],
        "output_config": {"effort": "high"},
        "context_management": {"edits": []},
        "metadata": {"user_id": "u-1"},
        "kc_unknown_field": {"x": 1},
    }
    r = httpx.post(
        f"{PROXY}/v1/messages",
        json=body,
        headers={"x-api-key": master_key, "anthropic-version": "2023-06-01"},
        timeout=30,
    )
    up = fake.requests()
    got = up[-1]["body"] if up else None
    save_capture("2.7-messages-unknown-fields", {"status": r.status_code, "resp": r.text[:400], "upstream": got})
    assert r.status_code == 200, r.text
    print(
        json.dumps(
            {k: (got or {}).get(k) for k in ("output_config", "context_management", "metadata", "kc_unknown_field")}
        )
    )


@pytest.mark.parametrize("target", ["openai/gpt-5.1", "anthropic/claude-sonnet-4-5"])
def test_long_cache_retention(target, fake, pi_client, probe, master_key, deploy, save_capture):
    """cacheRetention "long" (PI_CACHE_RETENTION=long) adds prompt_cache_retention: "24h" on openai-responses."""
    sse = json.loads(
        (
            __import__("pathlib").Path(__file__).parents[2] / "conformance/fixtures/openai-responses-text.json"
        ).read_text()
    )["sse"]
    dep = deploy(target)
    out = {}
    for label, fields in {
        "no-strip": [],
        "strip-prompt_cache_key": ["prompt_cache_key"],
        "strip-both": ["prompt_cache_key", "prompt_cache_retention"],
    }.items():
        fake.reset()
        if target.startswith("openai/"):
            fake.set("*", sse=sse)  # the fake streams Responses only from a recorded fixture
        probe.reset()
        if fields:
            probe.strip(*fields)
        ok, msg = pi_client(
            api="openai-responses",
            baseUrl=f"{PROXY}/v1",
            apiKey=master_key,
            modelId=dep,
            context=CTX,
            options={"sessionId": SESSION, "maxTokens": 256, "cacheRetention": "long"},
        )
        assert ok, msg
        sent = [e["keys"] for e in probe.events() if e["hook"] == "pre_call"]
        up = fake.requests()
        out[label] = {
            "stopReason": msg.get("stopReason"),
            "errorMessage": (msg.get("errorMessage") or "")[:240] or None,
            "pi_keys": sent[-1] if sent else None,
            "upstream_keys": sorted(up[-1]["body"]) if up else None,
        }
    save_capture(f"2.7-long-retention-{target.split('/')[0]}", out)
    assert "prompt_cache_retention" in out["no-strip"]["pi_keys"]
    assert out["strip-both"]["stopReason"] == "stop", out["strip-both"]
