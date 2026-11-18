"""Conformance (protocol-conformance "Ignorable Responses-only fields allowlist", 4.16): pi's Responses request with
`include` and `prompt_cache_key` to a Gemini model is accepted at log level INFO and DEBUG; the debug line naming
how each field was handled appears only at DEBUG. The DEBUG run uses a throwaway third gateway replica: the slot's
LiteLLM container cloned (same image id, env, mounts, network, plugin on) with `LITELLM_LOG=DEBUG`, removed after
the test (`docker run --rm`, no volumes). Golden fixtures per family: `test_golden_replay.py`."""

import json
import os
import socket
import subprocess
import time
import uuid

import httpx
import pytest
from kcstack import LITELLM, wait_until
from test_families import gemini_family

PROJECT = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")
SOURCE = f"{PROJECT}-litellm-1"


class DebugReplica:
    """The slot's gateway LiteLLM container, cloned with `LITELLM_LOG=DEBUG` on a free local port."""

    def __init__(self):
        info = json.loads(subprocess.run(["docker", "inspect", SOURCE], capture_output=True, check=True).stdout)[0]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.name = f"kc-debug-litellm-{uuid.uuid4().hex[:6]}"
        self.url = f"http://127.0.0.1:{port}"
        env = [e for e in info["Config"]["Env"] if not e.startswith("LITELLM_LOG=")] + ["LITELLM_LOG=DEBUG"]
        run = ["docker", "run", "--rm", "-d", "--name", self.name, "--network", f"{PROJECT}_default"]
        run += ["-p", f"127.0.0.1:{port}:4000"]
        for e in env:
            run += ["-e", e]
        for b in info["HostConfig"]["Binds"] or []:
            run += ["-v", b]
        run += [info["Image"], *info["Config"]["Cmd"]]
        subprocess.run(run, check=True, capture_output=True, timeout=120)

    def ready(self) -> bool:
        try:
            return httpx.get(f"{self.url}/health/readiness", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def stop(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, check=False, timeout=60)


def log_lines(container: str, since: float) -> list[str]:
    out = subprocess.run(
        ["docker", "logs", "--since", str(int(since) - 1), container], capture_output=True, text=True, check=False
    )
    return [x for x in (out.stdout + out.stderr).splitlines() if "ignorable fields" in x]


# pi's openai-responses request (pi-ai 1.5.2 `buildParams`) with a session id and a reasoning effort, minus the
# `reasoning` object: the Code Assist CustomLLM refuses `reasoning_effort` (see the xfail below)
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
    assert log_lines(SOURCE, since) == []
    replica = DebugReplica()
    try:
        assert wait_until(replica.ready, timeout=400, interval=3), "debug replica did not start"
        assert wait_until(  # the replica loads the kc world's deployment from the database
            lambda: kc.model in httpx.get(f"{replica.url}/v1/models", headers={"Authorization": f"Bearer {key}"}).text,
            timeout=120,
            interval=3,
        )
        since = time.time()
        send(replica.url, key, kc.model)
        lines = log_lines(replica.name, since)
    finally:
        replica.stop()
    assert any("include=pass" in x and "prompt_cache_key=pop" in x for x in lines), lines
    up = [r["body"] for r in fake.requests() if r["path"].startswith("/v1internal:")]
    assert len(up) == 2 and "prompt_cache_key" not in json.dumps(up), up


@pytest.mark.xfail(strict=True, reason="kc_gemini_code_assist refuses reasoning_effort (UnsupportedParamsError 400)")
def test_pi_reasoning_request_to_gemini_code_assist(kc, fake, pi_client):
    # pi with a reasoning Gemini model (thinking level set) through a Google AI Pro account: pi sends
    # `reasoning: {effort, summary}`; LiteLLM maps it to `reasoning_effort`, which the Code Assist CustomLLM does
    # not declare -> 400. Needs the CustomLLM to take (map to thinkingConfig) reasoning_effort: WP-gateway main.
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
