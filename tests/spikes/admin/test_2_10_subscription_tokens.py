"""Spike 2.10: ChatGPT and Copilot tokens injected as the deployment api_key, without LiteLLM's authenticators.

Records exactly which path, headers and auth LiteLLM 1.109.1 sends to the fake provider for
`chatgpt/`, `github_copilot/` and `openai/` (+ extra_headers) deployments, and checks the
file-based authenticators (auth.json / access-token / api-key.json) are not used.
Real subscription tokens are not available: the upstream acceptance of these requests is UNVERIFIED.
"""

import base64
import json
import subprocess
import uuid

import pytest
from kcstack import COMPOSE, FAKE_INTERNAL, ROOT

pytestmark = pytest.mark.spike

ACCOUNT_ID = "acct-spike-123"


def _b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


# Unsigned JWT shaped like a ChatGPT OAuth access token (only the claim LiteLLM decodes).
CHATGPT_TOKEN = ".".join(
    [_b64({"alg": "none"}), _b64({"https://api.openai.com/auth": {"chatgpt_account_id": ACCOUNT_ID}}), "sig"]
)
COPILOT_TOKEN = "tid=spike;exp=9999999999;sku=fake;8kp=1:fake-copilot-session-token"


def _deploy(admin, model: str, **params) -> str:
    """Registers a deployment; a wildcard `prov/*` model gets a wildcard public name `spike-x/*`."""
    mid = f"spike-{uuid.uuid4().hex[:8]}"
    name = f"{mid}/*" if model.endswith("/*") else mid
    body = {"model_name": name, "litellm_params": {"model": model, **params}, "model_info": {"id": mid}}
    admin.post("/model/new", json=body).raise_for_status()
    return mid


def _call(admin, name: str, api: str):
    if api == "chat":
        return admin.post("/v1/chat/completions", json={"model": name, "messages": [{"role": "user", "content": "hi"}]})
    return admin.post("/v1/responses", json={"model": name, "input": "hi"})


def _container_ls(service: str, path: str) -> str:
    r = subprocess.run(
        [*COMPOSE, "exec", "-T", service, "sh", "-c", f"ls -la {path} 2>&1 || true"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return r.stdout


def _hdr(req: dict) -> dict:
    return {k.lower(): v for k, v in req["headers"].items()}


@pytest.fixture
def admin(litellm_admin):
    created: list[str] = []
    yield litellm_admin["a"], created
    for n in created:
        litellm_admin["a"].post("/model/delete", json={"id": n})


def _responses_sse(text: str = "fake answer") -> list[dict]:
    """Responses-API SSE the ChatGPT backend streams (the fake only streams chat chunks by itself)."""
    resp = {
        "id": "resp_spike",
        "object": "response",
        "created_at": 1,
        "status": "completed",
        "model": "gpt-5",
        "output": [
            {
                "type": "message",
                "id": "msg_spike",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    }
    return [
        {
            "event": "response.created",
            "data": {"type": "response.created", "response": {**resp, "status": "in_progress", "output": []}},
        },
        {
            "event": "response.output_text.delta",
            "data": {
                "type": "response.output_text.delta",
                "item_id": "msg_spike",
                "output_index": 0,
                "content_index": 0,
                "delta": text,
            },
        },
        {"event": "response.completed", "data": {"type": "response.completed", "response": resp}},
    ]


def test_chatgpt_chat_without_provider_hits_authenticator(admin, fake):
    """chat on `chatgpt/<m>`: main.acompletion resolves the provider WITHOUT api_key -> file authenticator."""
    a, created = admin
    name = _deploy(a, "chatgpt/gpt-5", api_base=FAKE_INTERNAL, api_key=CHATGPT_TOKEN)
    created.append(name)
    r = _call(a, name, "chat")
    print(f"\n[chatgpt/chat no custom_llm_provider] status={r.status_code} body={r.text[:200]}")
    assert r.status_code == 400
    assert "ChatGPT device-code login needs a human" in r.text
    assert fake.requests() == []


@pytest.mark.parametrize("model", ["chatgpt/gpt-5", "chatgpt/*"])
@pytest.mark.parametrize("api", ["chat", "responses"])
def test_chatgpt_api_key_bypasses_authenticator(admin, fake, api, model):
    """With litellm_params.custom_llm_provider=chatgpt the deployment api_key is used on both APIs."""
    a, created = admin
    fake.set("*", sse=_responses_sse())
    name = _deploy(a, model, api_base=FAKE_INTERNAL, api_key=CHATGPT_TOKEN, custom_llm_provider="chatgpt")
    created.append(name)
    r = _call(a, f"{name}/gpt-5" if model.endswith("/*") else name, api)
    reqs = fake.requests()
    print(f"\n[chatgpt/{api} {model}] status={r.status_code} body={r.text[:300]}")
    for q in reqs:
        print(
            f"[chatgpt/{api} {model}] -> {q['path']} model={q['body'].get('model')} stream={q['body'].get('stream')} "
            f"store={q['body'].get('store')} headers={json.dumps(_hdr(q), sort_keys=True)}"
        )
    assert r.status_code == 200, r.text
    assert len(reqs) == 1
    h = _hdr(reqs[0])
    assert reqs[0]["path"] == "/v1/responses"  # chatgpt/ always speaks Responses to <api_base>/responses
    assert reqs[0]["body"]["model"] == "gpt-5"
    assert h["authorization"] == f"Bearer {CHATGPT_TOKEN}"
    assert h["chatgpt-account-id"] == ACCOUNT_ID  # decoded from the JWT claim, not from a file
    assert h["originator"] == "codex_cli_rs"
    # LiteLLM's file-based ChatGPT authenticator never wrote its auth file
    ls = _container_ls("litellm", "/root/.config/litellm/chatgpt")
    print(ls)
    assert "auth.json" not in ls


@pytest.mark.parametrize("provider", [None, "github_copilot"])
@pytest.mark.parametrize("api", ["chat", "responses"])
def test_github_copilot_api_key_ignored(admin, fake, api, provider):
    """github_copilot/ always asks its file-based Authenticator; the deployment api_key is never used."""
    a, created = admin
    extra = {"custom_llm_provider": provider} if provider else {}
    name = _deploy(a, "github_copilot/gpt-4o", api_base=FAKE_INTERNAL, api_key=COPILOT_TOKEN, **extra)
    created.append(name)
    r = _call(a, name, api)
    reqs = fake.requests()
    print(f"\n[copilot/{api} provider={provider}] status={r.status_code} body={r.text[:300]}")
    for q in reqs:
        print(f"[copilot/{api}] -> {q['path']} headers={json.dumps(_hdr(q), sort_keys=True)}")
    print(_container_ls("litellm", "/root/.config/litellm/github_copilot"))
    assert r.status_code in (400, 401), r.text
    assert "GitHub Copilot device-code login needs a human" in r.text
    assert reqs == []  # nothing reached the provider


@pytest.mark.parametrize("api", ["chat", "responses"])
def test_openai_fallback_with_copilot_headers(admin, fake, api):
    a, created = admin
    extra = {
        "copilot-integration-id": "vscode-chat",
        "editor-version": "vscode/1.95.0",
        "editor-plugin-version": "copilot-chat/0.26.7",
        "openai-intent": "conversation-panel",
        "x-github-api-version": "2025-04-01",
    }
    name = _deploy(a, "openai/gpt-4o", api_base=FAKE_INTERNAL, api_key=COPILOT_TOKEN, extra_headers=extra)
    created.append(name)
    r = _call(a, name, api)
    reqs = fake.requests()
    print(f"\n[openai+copilot/{api}] status={r.status_code}")
    for q in reqs:
        print(f"[openai+copilot/{api}] -> {q['path']} headers={json.dumps(_hdr(q), sort_keys=True)}")
    assert r.status_code == 200, r.text
    h = _hdr(reqs[0])
    assert reqs[0]["path"] == ("/v1/chat/completions" if api == "chat" else "/v1/responses")
    assert h["authorization"] == f"Bearer {COPILOT_TOKEN}"
    for k, v in extra.items():
        assert h[k] == v


@pytest.mark.parametrize("api", ["chat", "responses"])
def test_openai_fallback_with_chatgpt_headers(admin, fake, api):
    a, created = admin
    extra = {"ChatGPT-Account-Id": ACCOUNT_ID, "originator": "codex_cli_rs"}
    name = _deploy(a, "openai/gpt-5", api_base=FAKE_INTERNAL, api_key=CHATGPT_TOKEN, extra_headers=extra)
    created.append(name)
    r = _call(a, name, api)
    reqs = fake.requests()
    print(f"\n[openai+chatgpt/{api}] status={r.status_code}")
    for q in reqs:
        print(f"[openai+chatgpt/{api}] -> {q['path']} headers={json.dumps(_hdr(q), sort_keys=True)}")
    assert r.status_code == 200, r.text
    h = _hdr(reqs[0])
    assert h["authorization"] == f"Bearer {CHATGPT_TOKEN}"
    assert h["chatgpt-account-id"] == ACCOUNT_ID
    assert h["originator"] == "codex_cli_rs"


def test_extra_headers_authorization_override(admin, fake):
    """Can extra_headers carry Authorization itself (api_key placeholder)? Which one wins?"""
    a, created = admin
    name = _deploy(
        a,
        "openai/gpt-4o",
        api_base=FAKE_INTERNAL,
        api_key="placeholder",
        extra_headers={"Authorization": f"Bearer {COPILOT_TOKEN}"},
    )
    created.append(name)
    r = _call(a, name, "chat")
    reqs = fake.requests()
    print(f"\n[override] status={r.status_code} auth={_hdr(reqs[0])['authorization'] if reqs else None}")
    assert r.status_code == 200, r.text
    assert _hdr(reqs[0])["authorization"] == f"Bearer {COPILOT_TOKEN}"
