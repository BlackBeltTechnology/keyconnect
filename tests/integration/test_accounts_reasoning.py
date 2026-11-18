# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""WP-accounts L2: reasoning requests reach Kimi and Z.ai GLM accounts. Their deployments (`openai/*` at Kimi,
`anthropic/*` at Z.ai) serve model ids LiteLLM's cost map does not know under that provider (`openai/kimi-k2.6`),
so LiteLLM may refuse requests carrying `reasoning` with 400 (conformance finding, WP-gateway-conformance build
log). Kimi passes in the real wildcard shape; GLM over Chat/Responses needs WP-gateway's served-map entry (xfail).
Accounts overlay (`accounts_compose.yaml`): Kimi's device login runs against the fake OAuth server, both
deployments point at the fake provider.
"""

import json
import uuid

import httpx
import pytest
from kcstack import LITELLM, wait_until
from test_accounts_logins import FAKE_OAUTH, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_routing import keys  # noqa: F401  (fixture)
from test_websec_bff import user  # noqa: F401  (fixture)

# Shipped definition of each provider in this build, new version: https URLs at the fake OAuth server, the
# deployment's api_base at the fake provider.
POINT = """
import asyncio, sys
from urllib.parse import urlsplit
from sqlalchemy import select, func
from keyconnect_api.accounts import definitions
from keyconnect_api.db.models import ProviderDefinition
from keyconnect_api.identity import store

def swap(v):
    if isinstance(v, str) and v.startswith("https://"):
        u = urlsplit(v)
        return sys.argv[1] + u.path
    if isinstance(v, dict):
        return {k: swap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [swap(x) for x in v]
    return v

async def main():
    async with store.sessions()() as s, s.begin():
        for arg in sys.argv[2:]:
            pid, base = arg.split("=", 1)
            d = definitions.shipped()[pid]
            top = await s.scalar(select(func.max(ProviderDefinition.version)).where(ProviderDefinition.id == pid))
            body = swap(d.model_dump(by_alias=True, mode="json", exclude_none=True))
            body["version"] = (top or 0) + 1
            body["deployment"]["apiBase"] = base
            definitions.parse(body)
            s.add(ProviderDefinition(id=pid, version=body["version"], family=d.family, definition=body))
    print("ok")
asyncio.run(main())
"""
FAKE = "http://fake-provider:9000"


def _point() -> None:
    assert _py(POINT, FAKE_OAUTH, f"kimi={FAKE}/v1", f"zai_glm={FAKE}").strip() == "ok"


def _kimi(ben, fo) -> str:
    fo.post("/_control/script", json={"kind": "token", "answers": [], "access_prefix": "jwt"})
    st = ben.post("/api/app/logins", json={"provider_id": "kimi"})
    assert st.status_code == 201, st.text
    body = st.json()
    fo.post(
        "/_control/device", json={"user_code": body["device"]["user_code"], "account": f"kimi-{uuid.uuid4().hex[:6]}"}
    )
    assert wait_until(lambda: ben.get(f"/api/app/logins/{body['login_id']}").json()["status"] == "done", timeout=60)
    return ben.get(f"/api/app/logins/{body['login_id']}").json()["account_id"]


def _post(key: str, path: str, body: dict) -> httpx.Response:
    return httpx.post(
        f"{LITELLM['a']}{path}",
        headers={"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01"},
        json=body,
        timeout=60,
    )


def _upstream(fake, model: str) -> list[dict]:
    return [r["body"] for r in fake.requests() if r["body"].get("model") == model]


HI = {"role": "user", "content": "hi"}
THINK = {"type": "enabled", "budget_tokens": 1024}
TOOL = {
    "type": "function",
    "name": "Read",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
}


def test_kimi_reasoning_request_reaches_the_provider(ben, fo, fake, keys):
    """Responses with `reasoning` (and a tool), Chat Completions with `reasoning_effort` and Messages with `thinking`
    to a Kimi account -> 200 each, the provider got the reasoning request."""
    _point()
    assert _kimi(ben, fo)
    key = keys(ben.uid)
    model, hi = "moonshotai/kimi-k2.6", [{"role": "user", "content": "hi"}]
    for path, body in (
        ("/v1/responses", {"model": model, "input": "hi", "reasoning": {"effort": "low"}, "tools": [TOOL]}),
        ("/v1/chat/completions", {"model": model, "reasoning_effort": "low", "messages": hi}),
        ("/v1/messages", {"model": model, "max_tokens": 2048, "thinking": THINK, "messages": hi}),
    ):
        r = _post(key, path, body)
        assert r.status_code == 200, (path, r.text)
    sent = _upstream(fake, "kimi-k2.6")
    assert len(sent) == 3, [q["body"].get("model") for q in fake.requests()]
    assert all("reasoning" in json.dumps(b) for b in sent), sent


def _glm(ben, keys) -> str:
    _point()
    r = ben.post("/api/app/accounts", json={"provider_id": "zai_glm", "api_key": f"zai-{uuid.uuid4().hex[:8]}"})
    assert r.status_code == 201, r.text
    return keys(ben.uid)


def test_glm_messages_thinking_reaches_the_provider(ben, fake, keys):
    """Messages with `thinking` to a Z.ai GLM account -> 200, the provider got the thinking request."""
    key = _glm(ben, keys)
    body = {"model": "zai/glm-4.6", "max_tokens": 2048, "thinking": THINK, "messages": [HI]}
    r = _post(key, "/v1/messages", body)
    assert r.status_code == 200, r.text
    sent = _upstream(fake, "glm-4.6")
    assert len(sent) == 1 and sent[0]["thinking"] == THINK, sent


@pytest.mark.xfail(
    strict=True,
    reason="WP-gateway: LiteLLM's anthropic check looks up `glm-4.6` under anthropic (no cost-map entry; a wildcard "
    "deployment's model_info registers under `anthropic/*`) -> 400 'anthropic does not support parameters: "
    "[reasoning_effort]'. Fix: served model map entry `anthropic/glm-*` with supports_reasoning (parent decision).",
)
def test_glm_chat_and_responses_reasoning_reach_the_provider(ben, fake, keys):
    """Chat Completions `reasoning_effort` and Responses `reasoning` (pi's openai-responses) to a GLM account -> 200
    each, the provider got `thinking`."""
    key = _glm(ben, keys)
    for path, body in (
        ("/v1/chat/completions", {"model": "zai/glm-4.6", "reasoning_effort": "low", "messages": [HI]}),
        ("/v1/responses", {"model": "zai/glm-4.6", "input": "hi", "reasoning": {"effort": "low"}}),
    ):
        r = _post(key, path, body)
        assert r.status_code == 200, (path, r.text)
    sent = _upstream(fake, "glm-4.6")
    assert len(sent) == 2 and all("thinking" in b for b in sent), sent
