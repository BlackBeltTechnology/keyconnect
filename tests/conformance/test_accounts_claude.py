"""Conformance (WP-accounts, subscription-accounts "Claude logins add only Claude Code compat"): a pi Messages
request routed to a Claude Pro account (LiteLLM `anthropic/*` deployment holding an OAuth `sk-ant-oat` token,
api_base = the fake provider) reaches the provider with the client's body unchanged apart from Claude Code compat
(identity line as a separate first system block, `user-agent: claude-cli/...`, `x-app: cli`, the
`claude-code-20250219` beta; on by default, design D2 amendment).

Tasks 6.34, 3.39 (the same request through a plain LiteLLM without KeyConnect's plugin reaches the provider the
same way bar exactly the compat additions).
"""

import json
import os
import socket
import subprocess
import uuid

import httpx
import kc_test_containers as kct
from kcstack import LITELLM, wait_until

FAKE_ROOT = "http://fake-provider:9000"
OAT = "sk-ant-oat01-conformance-token"
IDENTITY_HEADERS = ("x-stainless-helper-method", "anthropic-client-name")
CC_IDENTITY = {"type": "text", "text": "You are Claude Code, Anthropic's official CLI for Claude."}
CC_HEADERS = ("user-agent", "x-app", "anthropic-beta", "content-length")  # compat's headers (and the longer body)
# LiteLLM's own OAuth handling (litellm/llms/anthropic/common_utils.py) sends these with an `sk-ant-oat` token
LITELLM_OAUTH = {"anthropic-dangerous-direct-browser-access": "true"}


BODY = {
    "max_tokens": 64,
    "system": "You are X",
    "tools": [{"name": "Read", "description": "Read a file", "input_schema": {"type": "object"}}],
    "messages": [{"role": "user", "content": "read README"}],
}


def _post(base: str, key: str, model: str) -> httpx.Response:
    return httpx.post(
        f"{base}/v1/messages",
        headers={"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01", "x-pi-session": "abc"},
        json={"model": model, **BODY},
        timeout=60,
    )


def _upstream(fake) -> tuple[dict, dict]:
    (up,) = [x for x in fake.requests() if x["path"] == "/v1/messages"]
    return up["body"], {k.lower(): v for k, v in up["headers"].items()}


def _send(kc, fake) -> tuple[dict, dict, dict]:
    body, _, up_body, h = _send_aid(kc, fake)
    return body, up_body, h


def _send_aid(kc, fake) -> tuple[dict, str, dict, dict]:
    ben = kc.user("ben", "platform")
    aid = kc.account(
        "C",
        kc.id("ana"),
        "platform",
        family="anthropic",
        provider="anthropic",
        litellm_params={"model": "anthropic/{aid}", "api_base": FAKE_ROOT, "api_key": OAT},
    )
    r = _post(LITELLM["a"], kc.key(ben), kc.model)
    assert r.status_code == 200, r.text
    up_body, h = _upstream(fake)
    return {"model": kc.model, **BODY}, aid, up_body, h


class PlainLiteLLM:
    """Throwaway container of the gateway's LiteLLM image with KeyConnect's plugin off: its own config (no
    `callbacks`, no custom routing, no database) with one static `anthropic/<aid>` deployment at the fake provider.
    Removed after the test (`docker run --rm`, no volumes)."""

    def __init__(self, tmp_path, aid: str, master_key: str, params: dict | None = None):
        """`params` replaces the `anthropic/<aid>` deployment's litellm_params (other providers, 4.5)."""
        params = params or {"model": f"anthropic/{aid}", "api_base": FAKE_ROOT, "api_key": OAT}
        cfg = {
            "model_list": [{"model_name": "plain", "litellm_params": params}],
            "litellm_settings": {"drop_params": False, "modify_params": False, "num_retries": 0},
            # the gateway's header forwarding (D1), so only the plugin differs
            "general_settings": {
                "master_key": "os.environ/LITELLM_MASTER_KEY",
                "forward_client_headers_to_llm_api": True,
            },
        }
        (tmp_path / "config.yaml").write_text(json.dumps(cfg))  # JSON is YAML
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.name = f"kc-plain-litellm-{uuid.uuid4().hex[:6]}"
        self.url = f"http://127.0.0.1:{self.port}"
        project = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")
        run = ["docker", "run", "--rm", "-d", *kct.owned(), "--name", self.name, "--network", f"{project}_default"]
        run += ["-p", f"127.0.0.1:{self.port}:4000", "-v", f"{tmp_path}:/kcplain:ro"]
        image = subprocess.run(  # the slot's gateway image (tags can be rebuilt meanwhile; the id cannot)
            ["docker", "inspect", "-f", "{{.Image}}", f"{project}-litellm-1"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        run += ["-e", f"LITELLM_MASTER_KEY={master_key}", image]
        run += ["--port", "4000", "--num_workers", "1", "--config", "/kcplain/config.yaml"]
        subprocess.run(run, check=True, capture_output=True, timeout=120)

    def ready(self) -> bool:
        try:
            return httpx.get(f"{self.url}/health/liveliness", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def stop(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, check=False, timeout=60)


def test_3_39_plugin_on_and_off_send_the_same_request(kc, fake, master_key, tmp_path):
    # E143: callbacks on (the gateway) vs off (plain LiteLLM, same image and deployment): the upstream request is
    # identical apart from the OAuth token (both hold the same one here, so it is compared too)
    _, aid, on_body, on_h = _send_aid(kc, fake)
    plain = PlainLiteLLM(tmp_path, aid, master_key)
    try:
        assert wait_until(plain.ready, timeout=400, interval=3), "plain LiteLLM did not start"
        fake.reset()
        r = _post(plain.url, master_key, "plain")
        assert r.status_code == 200, r.text
        off_body, off_h = _upstream(fake)
    finally:
        plain.stop()
    assert on_body == {**off_body, "system": [CC_IDENTITY, {"type": "text", "text": off_body["system"]}]}
    assert on_h.get("authorization") == off_h.get("authorization") == f"Bearer {OAT}"
    # without the plugin LiteLLM sends from Rust, whose HTTP client names no compression or connection
    skip = {*CC_HEADERS, "accept-encoding", "connection"}
    assert {k: v for k, v in on_h.items() if k not in skip} == {k: v for k, v in off_h.items() if k not in skip}
    betas = lambda h: set(h.get("anthropic-beta", "").replace(" ", "").split(","))  # noqa: E731
    assert betas(on_h) == betas(off_h) | {"claude-code-20250219"}
    assert on_h["x-app"] == "cli" and on_h["user-agent"].startswith("claude-cli/") and "x-app" not in off_h


def test_6_34_claude_login_adds_only_claude_code_compat(kc, fake):
    body, up_body, h = _send(kc, fake)
    # LiteLLM states the default `stream: false` explicitly (same meaning); the model id is the deployment's
    sent = {k: v for k, v in up_body.items() if k != "model" and (k, v) != ("stream", False)}
    expected = {k: v for k, v in body.items() if k != "model"}
    # compat: the identity line as a separate first block, the client's system prompt after it; no tool rename
    assert sent == {**expected, "system": [CC_IDENTITY, {"type": "text", "text": body["system"]}]}
    assert h.get("authorization") == f"Bearer {OAT}" and "x-api-key" not in h
    assert {"oauth-2025-04-20", "claude-code-20250219"} <= set(h.get("anthropic-beta", "").replace(" ", "").split(","))
    assert not [k for k in IDENTITY_HEADERS if k in h]
    assert all(h.get(k) == v for k, v in LITELLM_OAUTH.items())
    assert h["x-app"] == "cli" and h["user-agent"].startswith("claude-cli/")


def test_6_34_client_headers_reach_the_provider(kc, fake):
    _, _, h = _send(kc, fake)
    assert h.get("x-pi-session") == "abc"
