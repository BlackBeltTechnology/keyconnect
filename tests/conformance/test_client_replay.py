"""Conformance (protocol-conformance "Golden fixtures from real clients", 4.2): requests recorded from real client
CLIs (`fixtures/clients/<client>.json`, written by `record_clients.py`) are replayed through the gateway; the
provider must receive the client's request unchanged (the model id is the deployment's). `golden.diff` lists every
differing field. Claude Code: `/v1/messages` turn 1 and turn 2 (signed thinking + tool_use + tool_result), on an
API-key account and on a Claude subscription (where Claude Code compat must add nothing to Claude Code itself)."""

import json
import pathlib

import httpx
import pytest
from golden import check_replay
from kcstack import LITELLM
from streams import claude_sse, responses_sse, responses_text
from test_claude_code_compat import IDENTITY, claude_max, sent
from test_passthrough import claude, upstream

CLIENTS = pathlib.Path(__file__).parent / "fixtures" / "clients"
URL = LITELLM["a"]


def recorded(client: str) -> dict:
    return json.loads((CLIENTS / f"{client}.json").read_text())


CLAUDE_CODE = recorded("claude-code")


@pytest.mark.parametrize("turn", range(len(CLAUDE_CODE["requests"])), ids=lambda t: f"turn{t + 1}")
def test_claude_code_request_reaches_claude_unchanged(kc, fake, turn):
    # 4.2: Claude Code's recorded request (system prompt, tools, thinking, context_management, metadata, and in
    # turn 2 the signed thinking block) through the gateway -> the provider receives it as recorded
    ben = kc.user("ben", "platform")
    model = CLAUDE_CODE["requests"][turn]["body"]["model"]
    c = claude(kc, model=model)
    fake.set(model, sse=claude_sse([{"type": "text", "text": "ok"}], stop="end_turn"))
    rec = CLAUDE_CODE["requests"][turn]
    headers = {**rec["headers"], "x-api-key": kc.key(ben)}
    with httpx.stream(
        "POST", f"{URL}/v1/messages", headers=headers, json={**rec["body"], "model": kc.model}, timeout=60
    ) as r:
        assert r.status_code == 200, r.read()
        r.read()
    (sent,) = upstream(fake, "/v1/messages")
    assert c and sent["model"] == model
    check_replay(f"claude-code turn {turn + 1}", rec["body"], sent)
    # the body's beta features (context_management, interleaved thinking, ...) keep their anthropic-beta flags
    beta = next(x["headers"] for x in fake.requests() if x["path"] == "/v1/messages").get("anthropic-beta", "")
    assert set(rec["headers"]["anthropic-beta"].split(",")) <= set(beta.split(",")), beta


@pytest.mark.parametrize("turn", range(len(CLAUDE_CODE["requests"])), ids=lambda t: f"turn{t + 1}")
def test_claude_code_request_reaches_a_claude_subscription_unchanged(kc, fake, turn):
    # Claude Code itself (user-agent claude-cli/*) on a Claude Max account: Claude Code compat adds nothing, so
    # nothing doubles; the request reaches Claude as recorded
    ben = kc.user("ben", "platform")
    rec = CLAUDE_CODE["requests"][turn]
    model = rec["body"]["model"]
    claude_max(kc, models=(model,))
    headers = {**rec["headers"], "x-api-key": kc.key(ben)}
    with httpx.stream(
        "POST", f"{URL}/v1/messages", headers=headers, json={**rec["body"], "model": f"anthropic/{model}"}
    ) as r:
        assert r.status_code == 200, r.read()
        r.read()
    (up,) = sent(fake, model)
    check_replay(f"claude-code on Claude Max turn {turn + 1}", rec["body"], up["body"])
    assert IDENTITY not in json.dumps(up["body"]["system"])
    beta = {k.lower(): v for k, v in up["headers"].items()}["anthropic-beta"].replace(" ", "").split(",")
    assert len(beta) == len(set(beta))
    assert set(beta) == set(rec["headers"]["anthropic-beta"].split(",")) | {"oauth-2025-04-20"}


CODEX = recorded("codex")


def codex_replay(kc, fake, turn: int) -> tuple[dict, dict]:
    """Codex's recorded request `turn` through the gateway to an OpenAI account: (expected body, sent body)."""
    ben = kc.user("ben", "platform")
    aid = kc.account("A", kc.id("ana"), "platform")
    fake.set(aid, sse=responses_sse(aid, [responses_text("ok")]))
    rec = CODEX["requests"][turn]
    headers = {**rec["headers"], "Authorization": f"Bearer {kc.key(ben)}"}
    with httpx.stream(
        "POST", f"{URL}/v1/responses", headers=headers, json={**rec["body"], "model": kc.model}, timeout=60
    ) as r:
        assert r.status_code == 200, r.read()
        assert "response.completed" in r.read().decode()
    (sent,) = upstream(fake, "/v1/responses")
    assert sent["model"] == aid
    return {**rec["body"], "model": aid}, sent


@pytest.mark.parametrize("turn", range(len(CODEX["requests"])), ids=lambda t: f"turn{t + 1}")
def test_codex_request_reaches_openai_unchanged(kc, fake, turn):
    # 4.2: Codex's recorded Responses request (instructions as messages, tools, reasoning, include, store: false,
    # prompt_cache_key; turn 2 with function_call + output) to an OpenAI account -> unchanged, client_metadata too
    expected, sent = codex_replay(kc, fake, turn)
    check_replay(f"codex turn {turn + 1}", expected, sent)


def test_codex_client_metadata_is_not_dropped_silently(kc, fake):
    # "No parameter dropping in LiteLLM": a field the target does not take is refused with 400 or forwarded;
    # Codex's `client_metadata` (turn metadata, ChatGPT backend) is forwarded: the pre-call hook moves it into
    # `extra_body` (LiteLLM's Responses path drops a top-level one).
    expected, sent = codex_replay(kc, fake, 0)
    assert sent.get("client_metadata") == expected["client_metadata"]
