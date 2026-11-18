"""Conformance (WP-accounts, subscription-accounts "Claude logins add nothing to requests"): a pi Messages request
routed to a Claude Pro account (LiteLLM `anthropic/*` deployment holding an OAuth `sk-ant-oat` token, api_base =
the fake provider) reaches the provider with the client's body unchanged and no added client identity.

Task 6.34.
"""

import httpx
import pytest
from kcstack import LITELLM

FAKE_ROOT = "http://fake-provider:9000"
OAT = "sk-ant-oat01-conformance-token"
IDENTITY_HEADERS = ("x-app", "x-stainless-helper-method", "anthropic-client-name")
# LiteLLM's own OAuth handling (litellm/llms/anthropic/common_utils.py) sends these with an `sk-ant-oat` token
LITELLM_OAUTH = {"anthropic-dangerous-direct-browser-access": "true"}


def _send(kc, fake) -> tuple[dict, dict, dict]:
    ben = kc.user("ben", "platform")
    kc.account(
        "C",
        kc.id("ana"),
        "platform",
        family="anthropic",
        provider="anthropic",
        litellm_params={"model": "anthropic/{aid}", "api_base": FAKE_ROOT, "api_key": OAT},
    )
    body = {
        "model": kc.model,
        "max_tokens": 64,
        "system": "You are X",
        "tools": [{"name": "Read", "description": "Read a file", "input_schema": {"type": "object"}}],
        "messages": [{"role": "user", "content": "read README"}],
    }
    r = httpx.post(
        f"{LITELLM['a']}/v1/messages",
        headers={"Authorization": f"Bearer {kc.key(ben)}", "anthropic-version": "2023-06-01", "x-pi-session": "abc"},
        json=body,
        timeout=60,
    )
    assert r.status_code == 200, r.text
    (up,) = [x for x in fake.requests() if x["path"] == "/v1/messages"]
    return body, up["body"], {k.lower(): v for k, v in up["headers"].items()}


def test_6_34_claude_login_adds_nothing(kc, fake):
    body, up_body, h = _send(kc, fake)
    # LiteLLM states the default `stream: false` explicitly (same meaning); the model id is the deployment's
    sent = {k: v for k, v in up_body.items() if k != "model" and (k, v) != ("stream", False)}
    assert sent == {k: v for k, v in body.items() if k != "model"}  # no system block added, no tool rename
    assert h.get("authorization") == f"Bearer {OAT}" and "x-api-key" not in h
    assert "oauth-2025-04-20" in h.get("anthropic-beta", "")
    assert not [k for k in IDENTITY_HEADERS if k in h]
    assert all(h.get(k) == v for k, v in LITELLM_OAUTH.items())
    assert "claude-cli" not in h.get("user-agent", "") and "claude-code" not in h.get("user-agent", "")


@pytest.mark.xfail(strict=True, reason="LiteLLM does not forward client headers (no forward_client_headers_to_llm_api)")
def test_6_34_client_headers_reach_the_provider(kc, fake):
    _, _, h = _send(kc, fake)
    assert h.get("x-pi-session") == "abc"
