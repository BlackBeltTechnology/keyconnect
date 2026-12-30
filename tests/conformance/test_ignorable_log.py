"""Conformance (protocol-conformance "Ignorable Responses-only fields allowlist", 4.16): pi's Responses request with
`include` and `prompt_cache_key` to a Gemini model is accepted at log level INFO and DEBUG; the debug line naming
how each field was handled appears only at DEBUG. The DEBUG run uses a throwaway third gateway replica
(`replica.Replica`, the slot's LiteLLM container cloned with `LITELLM_LOG=DEBUG`).
Golden fixtures per family: `test_golden_replay.py`."""

import json
import subprocess
import time

import httpx
from kcstack import LITELLM, wait_until
from replica import SOURCE, Replica
from test_families import gemini_family


def log_lines(text: str) -> list[str]:
    return [x for x in text.splitlines() if "ignorable fields" in x]


def source_logs(since: float) -> str:
    cmd = ["docker", "logs", "--since", str(int(since) - 1), SOURCE]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return out.stdout + out.stderr


# pi's openai-responses request (pi-ai 1.5.2 `buildParams`) with a session id and a reasoning effort, minus the
# `reasoning` object (the reasoning case is its own test below)
PI_SHAPE = {
    "input": [{"role": "user", "content": [{"type": "input_text", "text": "hi"}]}],
    "instructions": "Be brief.",
    "stream": True,
    "prompt_cache_key": "pi-session-1",
    "store": False,
    "include": ["reasoning.encrypted_content"],
}


def send(base: str, key: str, model: str) -> str:
    """POST pi's request shape (streamed); the whole SSE body."""
    with httpx.stream(
        "POST",
        f"{base}/v1/responses",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, **PI_SHAPE},
        timeout=60,
    ) as r:
        body = r.read().decode()
        assert r.status_code == 200, body
    assert "response.completed" in body, body
    return body


def test_include_and_prompt_cache_key_logged_only_at_debug(kc, fake):
    # 4.16 (E181): pi request with include + prompt_cache_key to Gemini at INFO, then DEBUG -> 200 both; the debug
    # log names both fields (include passed, prompt_cache_key popped for Gemini) only at DEBUG
    ben = kc.user("ben", "platform")
    gemini_family(kc, fake)
    key = kc.key(ben)
    since = time.time()
    send(LITELLM["a"], key, kc.model)
    assert log_lines(source_logs(since)) == []
    replica = Replica(env={"LITELLM_LOG": "DEBUG"})
    try:
        assert wait_until(replica.ready, timeout=400, interval=3), "debug replica did not start"
        assert wait_until(  # the replica loads the kc world's deployment from the database
            lambda: kc.model in httpx.get(f"{replica.url}/v1/models", headers={"Authorization": f"Bearer {key}"}).text,
            timeout=120,
            interval=3,
        )
        # the replica's whole log, not `since` a host time: on a loaded host the Docker VM's clock can differ
        assert log_lines(replica.logs(1)) == []
        send(replica.url, key, kc.model)
        # the log line can trail the response on a loaded host: wait for it (bounded) before judging
        wait_until(lambda: log_lines(replica.logs(1)), timeout=15, interval=1)
        lines = log_lines(replica.logs(1))
    finally:
        replica.stop()
    assert any("include=pass" in x and "prompt_cache_key=pop" in x for x in lines), lines
    # a gateway process looks up the account's project once (loadCodeAssist); that is not a model call
    up = [r["body"] for r in fake.requests() if "enerateContent" in r["path"]]
    assert len(up) == 2 and "prompt_cache_key" not in json.dumps(up), up


def test_pi_reasoning_request_to_gemini_code_assist(kc, fake, pi_client):
    # pi with a reasoning Gemini model (thinking level set) through a Google AI Pro account: pi sends
    # `reasoning: {effort, summary}`; LiteLLM maps it to `reasoning_effort`; the plugin allows Gemini's own params on
    # Code Assist groups, so it becomes `thinkingConfig` (not a 400).
    ben = kc.user("ben", "platform")
    gemini_family(kc, fake)
    context = {"messages": [{"role": "user", "content": "hi", "timestamp": 0}]}
    m = pi_client(
        api="openai-responses",
        baseUrl=f"{LITELLM['a']}/v1",
        apiKey=kc.key(ben),
        modelId=kc.model,
        context=context,
        reasoning=True,
        options={"reasoningEffort": "low", "sessionId": "pi-session-1"},
    )
    assert m["stopReason"] == "stop", m.get("errorMessage")
