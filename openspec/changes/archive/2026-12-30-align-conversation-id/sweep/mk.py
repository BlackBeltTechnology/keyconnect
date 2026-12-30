import json, litellm, subprocess
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization as s
pem = rsa.generate_private_key(65537, 2048).private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode()
V = json.dumps({"type": "service_account", "project_id": "p", "private_key_id": "k", "private_key": pem, "client_email": "a@p.iam.gserviceaccount.com", "client_id": "1", "token_uri": "https://oauth2.googleapis.com/token"})
VAL = {"vertex_credentials": V, "vertex_project": "p", "vertex_location": "us-central1", "aws_region_name": "us-east-1", "aws_access_key_id": "AKIAX", "aws_secret_access_key": "sk", "api_version": "2025-01-01", "oci_key": pem, "oci_region": "us-ashburn-1", "oci_fingerprint": "aa:bb", "oci_tenancy": "ocid1.t", "oci_user": "ocid1.u", "oci_compartment_id": "ocid1.c", "azure_ad_token": None, "aws_session_token": None, "base_model": None, "aws_bedrock_runtime_endpoint": None, "zen_api_key": None, "gigachat_scope": "GIGACHAT_API_PERS", "gigachat_access_token": None, "token_exchange_scope": None, "token_exchange_audience": None, "space_id": None}
D = {}
for l in open("/x/defs.jsonl"):
    d = json.loads(l)
    if d["id"] not in D or d["version"] > D[d["id"]]["version"]: D[d["id"]] = d
def models(d):
    m = d["deployment"]["litellmModel"].split("/", 1)[0]
    got = [k.split("/", 1)[1] if k.startswith(m + "/") else k for k, v in litellm.model_cost.items() if v.get("litellm_provider") == m or (m == "vertex_ai" and str(v.get("litellm_provider")).startswith("vertex_ai")) if v.get("mode") in ("chat", "responses", None)]
    got = sorted(set(g for g in got if "*" not in g))
    if m == "opencode_go" or m == "chatgpt": return got or ["test-model"]
    fam, out = set(), []
    for g in got:
        f = g.replace("us.", "").split("-")[0].split(".")[0].split("/")[0]
        if f not in fam: fam.add(f); out.append(g)
    return out[:6] or ["test-model"]
_m = models
def models(d):
    if d["id"] == "clarifai": return ["openai.chat-completion.gpt-4o"]
    if d["id"] == "triton": return ["llama"]
    return _m(d)
ML, IDX = [], []
for i, d in sorted(D.items()):
    dep = d["deployment"]
    p = {}
    for f in d["fields"]:
        n = f["name"]
        if n in ("input_price_per_1m", "output_price_per_1m", "model"): continue
        if n == "api_base":
            if f["required"]: p[n] = "https://own.example.com/v1"
            continue
        v = VAL.get(n, "sk-sweep")
        if v is not None: p[n] = v
    if d["login"] != "api_key" or not d["fields"]: p["api_key"] = "sk-sweep"
    if dep.get("customLlmProvider"): p["custom_llm_provider"] = dep["customLlmProvider"]
    if dep.get("apiBase"): p["api_base"] = dep["apiBase"]
    if dep.get("extraHeaders"): p["extra_headers"] = dep["extraHeaders"]
    for m in models(d):
        name = f"{i}|{m}"
        ML.append({"model_name": name, "litellm_params": {"model": dep["litellmModel"].replace("*", m), **p}}); IDX.append(name)
for n, m, b in (("ocg_via_custom_openai", "custom_openai/glm-5.3", "https://opencode.ai/zen/go/v1"), ("ocg_new_base", "custom_openai/glm-5.3", "https://opencode.ai/inference/go/openai/v1"), ("zen_via_openai", "openai/gpt-5.6", "https://opencode.ai/zen/v1"), ("zen_via_anthropic", "anthropic/claude-haiku-5-5", "https://opencode.ai/zen")):
    ML.append({"model_name": n + "|m", "litellm_params": {"model": m, "api_key": "sk-sweep", "api_base": b}}); IDX.append(n + "|m")
json.dump(IDX, open("/x/index.json", "w"))
json.dump({"model_list": ML, "litellm_settings": {"callbacks": ["hook.hook"], "num_retries": 1, "drop_params": False, "modify_params": False, "custom_provider_map": [{"provider": "kc_gemini_code_assist", "custom_handler": "keyconnect_plugin.gemini_code_assist.handler"}]}, "router_settings": {"num_retries": 1, "retry_after": 0, "disable_cooldowns": True}, "general_settings": {"forward_client_headers_to_llm_api": True, "master_key": "sk-1234"}}, open("/x/cfg.yaml", "w"))
print(len(D), "providers", len(IDX), "models")
