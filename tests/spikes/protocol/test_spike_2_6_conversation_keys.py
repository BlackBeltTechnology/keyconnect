"""Spike 2.6: what pi's openai-responses client and Claude Code send as conversation keys
(`prompt_cache_key`, `x-session-id`, `metadata.user_id`), and what of it the plugin's pre-call hook sees.

pi: pi-ai 1.5.2 via tests/conformance/pi_client.mjs (sessionId option = what the pi agent passes every turn).
Claude Code: `npx -y @anthropic-ai/claude-code` (whatever npm serves; version recorded in the capture), run with
an isolated CLAUDE_CONFIG_DIR, a dummy key and ANTHROPIC_BASE_URL at the fake provider or at the proxy.
"""

import json
import os
import pathlib
import shutil
import subprocess
import tempfile

import pytest
from kcstack import FAKE, PROXY

pytestmark = pytest.mark.spike

SESSION = "pi-session-0b7c2d4e-1111-4222-8333-944455556666"
CONV_HEADERS = (
    "x-session-id",
    "session-id",
    "session_id",
    "x-client-request-id",
    "x-session-affinity",
    "x-claude-code-session-id",
)


def _conv_view(req: dict) -> dict:
    b, h = req["body"], req["headers"]
    return {
        "path": req["path"],
        "model": b.get("model"),
        "prompt_cache_key": b.get("prompt_cache_key"),
        "previous_response_id": b.get("previous_response_id"),
        "metadata": b.get("metadata"),
        "conv_headers": {k: v for k, v in h.items() if k in CONV_HEADERS},
        "user_agent": h.get("user-agent"),
        "top_level_keys": sorted(b),
    }


def _claude(base_url: str, api_key: str, prompt: str, *extra: str, home: str) -> subprocess.CompletedProcess:
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))},
        "CLAUDE_CONFIG_DIR": home,
        "ANTHROPIC_BASE_URL": base_url,
        "ANTHROPIC_API_KEY": api_key,
        "DISABLE_TELEMETRY": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    return subprocess.run(
        ["npx", "-y", "@anthropic-ai/claude-code", "-p", prompt, "--max-turns", "1", *extra],
        env=env,
        cwd=home,
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )


@pytest.fixture
def cc_home():
    if not shutil.which("npx"):
        pytest.skip("npx missing")
    d = tempfile.mkdtemp(prefix="kc-cc-")
    yield d
    shutil.rmtree(d, ignore_errors=True)


def test_pi_conversation_keys(fake, pi_client, probe, master_key, deploy, save_capture):
    """pi openai-responses: sessionId -> prompt_cache_key + session-id/x-client-request-id headers; none without it."""
    sse = json.loads(
        (pathlib.Path(__file__).parents[2] / "conformance/fixtures/openai-responses-text.json").read_text()
    )["sse"]
    dep = deploy("openai/gpt-5.1")
    ctx = {"systemPrompt": "Be brief.", "messages": [{"role": "user", "content": "Say hello.", "timestamp": 0}]}
    out = {}
    for label, opts in {
        "with-session": {"sessionId": SESSION},
        "no-session": {},
        "cache-none": {"sessionId": SESSION, "cacheRetention": "none"},
    }.items():
        fake.reset()
        fake.set("*", sse=sse)
        probe.reset()
        ok, msg = pi_client(
            api="openai-responses", baseUrl=f"{PROXY}/v1", apiKey=master_key, modelId=dep, context=ctx, options=opts
        )
        assert ok, msg
        assert msg["stopReason"] == "stop", msg
        upstream = fake.requests()[-1]
        pre = [e for e in probe.events() if e["hook"] == "pre_call"]
        out[label] = {"upstream": _conv_view(upstream), "pre_call_conv": pre[-1]["conv"] if pre else None}
    save_capture("2.6-pi-openai-responses-conversation-keys", out)
    w = out["with-session"]
    assert w["upstream"]["prompt_cache_key"] == SESSION
    assert w["pre_call_conv"]["prompt_cache_key"] == SESSION
    assert out["no-session"]["upstream"]["prompt_cache_key"] is None
    assert out["cache-none"]["upstream"]["prompt_cache_key"] is None


def test_pi_anthropic_messages_no_conversation_key(fake, pi_client, probe, master_key, deploy, save_capture):
    """pi anthropic-messages to a non-anthropic.com base URL: no key field or header unless metadata is passed."""
    dep = deploy("anthropic/claude-sonnet-4-5")
    ctx = {"systemPrompt": "Be brief.", "messages": [{"role": "user", "content": "Say hello.", "timestamp": 0}]}
    probe.reset()
    ok, msg = pi_client(
        api="anthropic-messages",
        baseUrl=PROXY,
        apiKey=master_key,
        modelId=dep,
        context=ctx,
        options={"sessionId": SESSION},
    )
    assert ok and msg["stopReason"] == "stop", msg
    up = _conv_view(fake.requests()[-1])
    pre = [e for e in probe.events() if e["hook"] == "pre_call"][-1]["conv"]
    save_capture("2.6-pi-anthropic-messages-conversation-keys", {"upstream": up, "pre_call_conv": pre})
    assert up["metadata"] is None and not up["conv_headers"]
    assert SESSION not in json.dumps(up)


def test_claude_code_conversation_keys(fake, probe, master_key, deploy, cc_home, save_capture):
    """Claude Code: metadata.user_id (JSON string with session_id) + x-claude-code-session-id; stable on --resume."""
    # 1. Claude Code straight at the fake provider (= its raw request).
    fake.reset()
    r = _claude(FAKE, "sk-ant-dummy-spike", "Say hello.", home=cc_home)
    assert r.returncode == 0, r.stderr[-800:]
    version = subprocess.run(
        ["npx", "-y", "@anthropic-ai/claude-code", "--version"], capture_output=True, text=True, check=False
    ).stdout.strip()
    direct = [_conv_view(x) for x in fake.requests() if x["path"].startswith("/v1/messages")]
    assert direct, "Claude Code sent nothing"
    uid = json.loads(direct[-1]["metadata"]["user_id"])
    sid = uid["session_id"]
    assert direct[-1]["conv_headers"].get("x-claude-code-session-id") == sid
    # 2. turn 2 of the same session (--resume) keeps the same session_id.
    fake.reset()
    r2 = _claude(FAKE, "sk-ant-dummy-spike", "Again.", "--resume", sid, home=cc_home)
    resumed = [_conv_view(x) for x in fake.requests() if x["path"].startswith("/v1/messages")]
    # 3. through Caddy -> LiteLLM /v1/messages -> fake provider.
    dep = deploy("anthropic/claude-sonnet-4-5")
    fake.reset()
    probe.reset()
    r3 = _claude(PROXY, master_key, "Say hello.", "--model", dep, home=cc_home)
    proxied = [_conv_view(x) for x in fake.requests() if x["path"].startswith("/v1/messages")]
    pre = [e["conv"] for e in probe.events() if e["hook"] == "pre_call"]
    save_capture(
        "2.6-claude-code-conversation-keys",
        {
            "claude_code_version": version,
            "direct": direct,
            "resume": {"rc": r2.returncode, "stderr": r2.stderr[-300:], "requests": resumed},
            "proxy": {
                "rc": r3.returncode,
                "stdout": r3.stdout[-300:],
                "stderr": r3.stderr[-300:],
                "upstream": proxied,
                "pre_call_conv": pre,
            },
        },
    )
    assert resumed and json.loads(resumed[-1]["metadata"]["user_id"])["session_id"] == sid
    assert r3.returncode == 0, r3.stderr[-800:]
    # LiteLLM forwards metadata.user_id unchanged; the hook sees it and the session header.
    proxied_sid = json.loads(proxied[-1]["metadata"]["user_id"])["session_id"]
    assert pre and pre[-1]["metadata.user_id"] == proxied[-1]["metadata"]["user_id"], pre
    assert pre[-1]["conv_headers"].get("x-claude-code-session-id") == proxied_sid
