"""Conformance: Claude Code compat on Claude subscription accounts (design D2 amendment; gateway-runtime "Claude Code
compat for Claude subscriptions", "Per-model provider refusals"). The fake reproduces Anthropic's live answer on a
Claude Max token (`claude_code_only`: `claude-haiku-5-5` -> 429 `rate_limit_error` "Error" without unified headers
unless Claude Code's identity block is first). Accounts are wildcard `anthropic/*` deployments holding an
`sk-ant-oat` token, as keyconnect-api writes them.

- pi's requests (Messages, Responses bridge, Chat Completions) now pass: the identity line is a separate first
  system block, pi's system prompt follows unchanged, Claude Code's headers and beta are added;
- a recorded Claude Code request stays byte-identical (nothing doubled; `test_client_replay.py`);
- a per-model refusal cools down only that model: another model on the same account keeps working, and the client
  gets Anthropic's status and message (not `keyconnect_no_room`).
"""

import json

import httpx
import pytest
from kcstack import LITELLM, PROXY
from test_accounts_claude import FAKE_ROOT, OAT

IDENTITY = "You are Claude Code, Anthropic's official CLI for Claude."
HAIKU5, HAIKU4 = "claude-haiku-5-5", "claude-haiku-4-5"
REFUSAL = {"type": "error", "error": {"type": "rate_limit_error", "message": "Error"}}
BASES = {"anthropic-messages": PROXY, "openai-responses": f"{PROXY}/v1", "openai-completions": f"{PROXY}/v1"}
CONTEXT = {"systemPrompt": "Be brief.", "messages": [{"role": "user", "content": "Say hello.", "timestamp": 0}]}


def claude_max(kc, models=(HAIKU5, HAIKU4)) -> str:
    return kc.account(
        "MAX",
        kc.id("ana"),
        "platform",
        model_name="anthropic/*",
        models=[f"anthropic/{m}" for m in models],
        family="anthropic",
        provider="anthropic",
        quota_headers="anthropic_unified",
        litellm_params={"model": "anthropic/*", "api_base": FAKE_ROOT, "api_key": OAT},
    )


def sent(fake, model: str) -> list[dict]:
    return [r for r in fake.requests() if r["path"] == "/v1/messages" and (r["body"] or {}).get("model") == model]


def messages(key: str, model: str) -> httpx.Response:
    body = {"model": f"anthropic/{model}", "max_tokens": 64, "messages": [{"role": "user", "content": "hi"}]}
    headers = {"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"}
    return httpx.post(f"{LITELLM['a']}/v1/messages", headers=headers, json=body, timeout=60)


@pytest.mark.parametrize("api", list(BASES))
def test_pi_request_passes_on_a_claude_subscription(kc, fake, pi_client, api):
    ben = kc.user("ben", "platform")
    claude_max(kc)
    fake.set(HAIKU5, claude_code_only=True)
    out = pi_client(api=api, baseUrl=BASES[api], apiKey=kc.key(ben), modelId=f"anthropic/{HAIKU5}", context=CONTEXT)
    assert out["stopReason"] == "stop", out
    (up,) = sent(fake, HAIKU5)
    system = up["body"]["system"]
    assert [b["text"] for b in system] == [IDENTITY, "Be brief."]  # a separate first block, pi's prompt intact
    h = {k.lower(): v for k, v in up["headers"].items()}
    assert h["user-agent"].startswith("claude-cli/") and h["user-agent"].endswith(" (external, cli)")
    assert h["x-app"] == "cli" and h["authorization"] == f"Bearer {OAT}"
    assert {"claude-code-20250219", "oauth-2025-04-20"} <= set(h["anthropic-beta"].replace(" ", "").split(","))


def test_per_model_refusal_does_not_block_another_model(kc, fake):
    ben = kc.user("ben", "platform")
    aid = claude_max(kc)
    key = kc.key(ben)
    fake.set(HAIKU5, status=429, body=REFUSAL)  # Anthropic refuses this model even with the identity block
    r = messages(key, HAIKU5)
    assert r.status_code == 429, r.text
    assert "rate_limit_error" in r.text and "keyconnect_no_room" not in r.text, r.text
    assert len(sent(fake, HAIKU5)) == 1
    # the account is not cooled down: another model on it answers
    assert not kc.r.hget(f"kc:cool:{aid}", "until_ms")
    assert json.loads(kc.r.hget(f"kc:coolm:{aid}", f"anthropic/{HAIKU5}"))["message"] == "Error"
    ok = messages(key, HAIKU4)
    assert ok.status_code == 200, ok.text
    # inside the model's short cooldown: Anthropic's error again (no upstream call), with Retry-After
    again = messages(key, HAIKU5)
    assert again.status_code == 429 and "rate_limit_error" in again.text and "keyconnect" not in again.text
    assert len(sent(fake, HAIKU5)) == 1
