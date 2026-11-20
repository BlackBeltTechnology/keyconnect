"""Conformance (protocol-conformance "No client impersonation outside Claude Code compat", 4.5): a pi request routed
to a ChatGPT subscription account (LiteLLM `chatgpt/*` deployment holding the access token, api_base = the fake
provider) reaches the provider with the same headers whether KeyConnect's plugin is on (the gateway) or off (a plain
LiteLLM of the same image with the same deployment): every header beyond pi's request and the token comes from
LiteLLM's ChatGPT provider, none from KeyConnect. Claude Code compat applies only to Claude subscription (OAuth)
accounts (`test_claude_code_compat.py`, `test_accounts_claude.py`): an Anthropic API-key account gets none of it."""

from kcstack import PROXY, wait_until
from streams import responses_sse, responses_text
from test_accounts_claude import PlainLiteLLM
from test_passthrough import FAKE_ROOT, claude

TOKEN = "eyJhbGciOi.chatgpt-access-token.conformance"
CONTEXT = {"systemPrompt": "Be brief.", "messages": [{"role": "user", "content": "Say hello.", "timestamp": 0}]}


def chatgpt_params(aid: str) -> dict:
    # spike 2.10: `custom_llm_provider: chatgpt` makes LiteLLM use the deployment's token (no file authenticator)
    return {
        "model": f"chatgpt/{aid}",
        "custom_llm_provider": "chatgpt",
        "api_base": f"{FAKE_ROOT}/v1",
        "api_key": TOKEN,
    }


def upstream(fake) -> tuple[dict, dict]:
    (up,) = [x for x in fake.requests() if x["path"] == "/v1/responses"]
    return up["body"], {k.lower(): v for k, v in up["headers"].items()}


def test_chatgpt_request_headers_identical_with_plugin_on_and_off(kc, fake, master_key, pi_client, tmp_path):
    # 4.5 (E170): pi -> ChatGPT account with the plugin on vs off -> identical header sets, no KeyConnect header,
    # no user-agent change
    ben = kc.user("ben", "platform")
    aid = kc.account("GPT", kc.id("ana"), "platform", litellm_params=chatgpt_params("{aid}"), provider="chatgpt")
    fake.set(aid, sse=responses_sse(aid, [responses_text("hello")]))
    on = pi_client(api="openai-responses", baseUrl=f"{PROXY}/v1", apiKey=kc.key(ben), modelId=kc.model, context=CONTEXT)
    assert on["stopReason"] == "stop", on
    on_body, on_h = upstream(fake)

    plain = PlainLiteLLM(tmp_path, aid, master_key, chatgpt_params(aid))
    try:
        assert wait_until(plain.ready, timeout=400, interval=3), "plain LiteLLM did not start"
        fake.reset()
        fake.set(aid, sse=responses_sse(aid, [responses_text("hello")]))
        off = pi_client(
            api="openai-responses", baseUrl=f"{plain.url}/v1", apiKey=master_key, modelId="plain", context=CONTEXT
        )
        assert off["stopReason"] == "stop", off
        off_body, off_h = upstream(fake)
    finally:
        plain.stop()
    assert on_h.get("authorization") == f"Bearer {TOKEN}"
    assert set(on_h) == set(off_h)
    # LiteLLM's ChatGPT provider mints a fresh `session_id` per request (ensure_chatgpt_session_id): same header,
    # different uuid; every other value is identical
    assert {k: v for k, v in on_h.items() if k != "session_id"} == {k: v for k, v in off_h.items() if k != "session_id"}
    assert on_body == off_body
    assert not [k for k in on_h if "keyconnect" in k or k.startswith("x-kc")], on_h


def test_claude_api_key_account_gets_no_claude_code_compat(kc, fake, pi_client):
    # compat is for Claude subscriptions only: a pi request to an Anthropic API-key account carries no identity
    # block, no claude-cli user-agent, no x-app and no claude-code beta
    ben = kc.user("ben", "platform")
    aid = claude(kc)
    out = pi_client(api="anthropic-messages", baseUrl=PROXY, apiKey=kc.key(ben), modelId=kc.model, context=CONTEXT)
    assert out["stopReason"] == "stop", out
    (up,) = [x for x in fake.requests() if x["path"] == "/v1/messages"]
    h = {k.lower(): v for k, v in up["headers"].items()}
    assert up["body"]["model"] == aid and "Claude Code" not in str(up["body"].get("system"))
    assert "x-app" not in h and "claude-cli" not in h.get("user-agent", "")
    assert "claude-code-20250219" not in h.get("anthropic-beta", "")
