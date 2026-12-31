"""Runs inside the LiteLLM image with `--network none` and this folder at /x: a LiteLLM proxy with one deployment per
provider definition (dummy credentials), asked in every dialect, streamed and not, with and without a conversation id.
Reads definitions.jsonl, writes wire.jsonl (what would have gone out)."""

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

SESSION = "0199aaaa-5555-4000-8000-000000000001"
URL = "http://127.0.0.1:4000"
KEY = "sk-" + secrets.token_hex(24)
os.environ |= {"PYTHONPATH": "/x", "HOME": "/tmp", "LITELLM_LOCAL_MODEL_COST_MAP": "True"}
PEM = (
    rsa.generate_private_key(65537, 2048)
    .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    .decode()
)
GOOGLE = {
    "type": "service_account",
    "project_id": "p",
    "private_key_id": "k",
    "private_key": PEM,
    "client_email": "a@p.iam.gserviceaccount.com",
    "client_id": "1",
    "token_uri": "https://oauth2.googleapis.com/token",
}
VALUES = {
    "vertex_credentials": json.dumps(GOOGLE),
    "vertex_location": "us-central1",
    "aws_region_name": "us-east-1",
    "api_version": "2025-01-01",
    "oci_key": PEM,
    "oci_region": "us-ashburn-1",
    "gigachat_scope": "GIGACHAT_API_PERS",
}
# form fields that are optional alternatives to the ones filled in, or no LiteLLM parameter
LEFT_OUT = {
    "api_base",
    "aws_bedrock_runtime_endpoint",
    "aws_session_token",
    "azure_ad_token",
    "base_model",
    "gigachat_access_token",
    "input_price_per_1m",
    "model",
    "output_price_per_1m",
    "space_id",
    "token_exchange_audience",
    "token_exchange_scope",
    "zen_api_key",
}
OWN = {
    "gemini": {"extra_body": {"project": "p"}},  # else it is asked for first
    "triton": {"api_base": "https://own.example.com/generate"},
}
# model ids a provider cannot do without; every other one gets the first chat model of LiteLLM's list
MODELS = {
    "vertex_ai": ["gemini-2.0-flash"],  # the first one listed goes over gRPC, which the hook does not see
    "clarifai": ["openai.chat-completion.gpt-4o"],
    "opencode_go": ["glm-5.3", "minimax-m3", "qwen3.7-max"],  # Chat, Messages
}
# OpenCode connected by its address
BY_ADDRESS = {
    "opencode_as_custom_openai": ("custom_openai/glm-5.3", "https://opencode.ai/zen/go/v1"),
    "opencode_as_openai": ("openai/gpt-5.6", "https://opencode.ai/zen/v1"),
    "opencode_as_anthropic": ("anthropic/claude-haiku-4-5", "https://opencode.ai/zen"),
}
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]
DIALECTS = {
    "chat": ("/v1/chat/completions", {"messages": MESSAGES}),
    "responses": ("/v1/responses", {"input": MESSAGES[1:], "instructions": "s"}),
    "messages": ("/v1/messages", {"system": "s", "messages": MESSAGES[1:], "max_tokens": 20}),
}


def params(d: dict) -> dict:
    out = {}
    for f in d["fields"]:
        name = f["name"]
        if name == "api_base" and f["required"]:
            out[name] = "https://own.example.com/v1"
        elif name not in LEFT_OUT:
            out[name] = VALUES.get(name, "sk-sweep")
    if d["login"] != "api_key" or not d["fields"]:
        out["api_key"] = "sk-sweep"
    dep = d["deployment"]
    out |= {"custom_llm_provider": dep["customLlmProvider"]} if dep.get("customLlmProvider") else {}
    out |= {"api_base": dep["apiBase"]} if dep.get("apiBase") else {}
    out |= {"extra_headers": dep["extraHeaders"]} if dep.get("extraHeaders") else {}
    return out | OWN.get(d["id"], {})


def models(d: dict) -> list[str]:
    import litellm  # after main() set the environment

    prefix = d["deployment"]["litellmModel"].split("/", 1)[0]
    listed = sorted(
        k.removeprefix(f"{prefix}/")
        for k, v in litellm.model_cost.items()
        if v.get("litellm_provider") == prefix and v.get("mode") == "chat" and "*" not in k and "classify" not in k
    )
    return MODELS.get(d["id"]) or listed[:1] or ["test-model"]


def post(path: str, body: dict, headers: dict) -> None:
    headers = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json", **headers}
    try:
        urllib.request.urlopen(
            urllib.request.Request(URL + path, json.dumps(body).encode(), headers), timeout=60
        ).read()
    except urllib.error.HTTPError as e:  # every recorded request is answered with an error
        reason = e.read()[:600].decode("utf8", "replace")
        if "recorded" not in reason:  # nothing was sent: why
            with open("/x/silent.jsonl", "a") as f:
                f.write(json.dumps({"case": headers["sweep-case"], "why": reason}) + "\n")


def main() -> None:
    deployments = []
    for line in open("/x/definitions.jsonl"):
        d = json.loads(line)
        for m in models(d):
            p = {"model": d["deployment"]["litellmModel"].replace("*", m), **params(d)}
            deployments.append({"model_name": f"{d['id']}|{m}", "litellm_params": p})
    for name, (model, base) in BY_ADDRESS.items():
        p = {"model": model, "api_base": base, "api_key": "sk-sweep"}
        deployments.append({"model_name": f"{name}|m", "litellm_params": p})
    handler = {"provider": "kc_gemini_code_assist", "custom_handler": "keyconnect_plugin.gemini_code_assist.handler"}
    config = {  # as ops/litellm/config.yaml, without KeyConnect's callback, database and retries
        "model_list": deployments,
        "litellm_settings": {"callbacks": ["hook.hook"], "num_retries": 0, "custom_provider_map": [handler]},
        "router_settings": {"num_retries": 1, "retry_after": 0, "disable_cooldowns": True},
        "general_settings": {"master_key": KEY, "forward_client_headers_to_llm_api": True},
    }
    with open("/tmp/config.yaml", "w") as f:
        json.dump(config, f)
    log = open("/x/proxy.log", "w")
    cmd = [os.path.join(os.path.dirname(sys.executable), "litellm"), "--config", "/tmp/config.yaml", "--port", "4000"]
    proxy = subprocess.Popen(cmd, stdout=log, stderr=log)
    for _ in range(180):
        try:
            urllib.request.urlopen(f"{URL}/health/liveliness", timeout=2)
            break
        except OSError:
            time.sleep(1)
    for name in [d["model_name"] for d in deployments]:
        for dialect, (path, body) in DIALECTS.items():
            for stream in (False, True):
                for mode in ("without", "with"):
                    headers = {"sweep-case": f"{name}|{dialect}|{'stream' if stream else 'whole'}|{mode}"}
                    headers |= {"sweep-session": SESSION} if mode == "with" else {}
                    post(path, {"model": name, **body, "stream": stream}, headers)
    proxy.terminate()


main()
