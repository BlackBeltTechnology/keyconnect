"""Generated provider definitions (subscription-accounts "Every LiteLLM provider is connectable"). Pure.

`generate(litellm, models_dev, handwritten)` turns LiteLLM's provider list (`providers.json`, written by
`model-map-init` from the pinned image: `keyconnect_plugin.providers.snapshot`) joined with models.dev's provider
metadata (name, env var, api URL) into one `login: api_key`, `plan: metered` definition per chat-capable LiteLLM
provider. The form fields are LiteLLM's own credential fields (`provider_create_fields.json`, its Admin UI form)
minus the ones that make LiteLLM use the gateway host's identity or files. Rules:

- not chat-capable, text-completion variants and LiteLLM's own logins (`chatgpt`, `github_copilot`) are skipped;
- hand-written definitions win: a provider served by a hand-written pay-per-token definition (same model prefix or
  LiteLLM backend) is skipped. A hand-written plan claims nothing: a provider whose id or model prefix a hand-written
  definition has gets `_api` (Gemini API next to Gemini, Z.ai API next to the Z.ai plan);
- the base URL is required where LiteLLM requires it, where the only known default is loopback / private (Ollama),
  and for self-hosted or bring-your-own-endpoint providers (`SELF_HOSTED`: LiteLLM has no flag for those);
- with no base URL to enter, at least one secret is required (`require_secret`): a deployment never falls back to
  the gateway's own environment;
- an own endpoint whose models the catalog does not price (`priced`) asks for the input and output price;
- SageMaker gets an "Endpoint name" field (`model`: the deployment's model, not a credential).
"""

import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

from .definitions import DOLLAR_PLANS, PRICE_FIELDS, ConnectField, Definition, parse

SOURCE = "litellm provider_create_fields.json"
# not offered, each with why: LiteLLM's own logins, and providers no chat request can reach with what the form asks.
# The provider sweep (tests/conformance) fails when an offered one sends nothing.
SKIP = {
    "chatgpt": "LiteLLM's own login",
    "github_copilot": "LiteLLM's own login",
    "openai_like": "completion() has no route (embeddings only); `custom_openai` is the chat entry",
    "fal_ai": "takes a single user message, no system prompt",
    "gdc": "needs vertex_project, which the form has no field for",
    "gradient_ai": "refuses the router's max_retries",
    "microsoft_365_copilot": "needs token_exchange_endpoint, which the form leaves out",
    "predibase": "needs tenant_id, which the form has no field for",
    "sagemaker": "needs AWS keys, which the form has no field for (`sagemaker_chat` works)",
    "sagemaker_nova": "needs AWS keys, which the form has no field for",
    "vertex_ai_beta": "needs vertex_credentials, which the form has no field for",
    "vllm": "needs the vllm library; `hosted_vllm` is the server form",
}
# names models.dev and LiteLLM would not tell apart from the plan's
NAMES = {"zai": "Z.ai API"}
# credential params that make LiteLLM use the gateway host's identity, files or a token URL of the user's choice
AMBIENT = frozenset(
    {
        "aws_profile_name",
        "aws_role_name",
        "aws_session_name",
        "aws_web_identity_token",
        "gigachat_auth_url",
        "token_exchange_endpoint",
        "token_exchange_profile",
        "github_copilot_host",
    }
)
# bring-your-own-endpoint providers: LiteLLM lists `api_base` as optional because its default is the local host
SELF_HOSTED = frozenset(
    {
        "custom",
        "custom_openai",
        "openai_like",
        "hosted_vllm",
        "vllm",
        "lm_studio",
        "llamafile",
        "oobabooga",
        "ollama",
        "ollama_chat",
        "litellm_proxy",
        "docker_model_runner",
        "lemonade",
        "triton",
        "petals",
        "xinference",
        "databricks",
        "cloudflare",
        "heroku",
        "predibase",
        "watsonx",
    }
)
ENDPOINT_MODEL = frozenset({"sagemaker", "sagemaker_chat", "sagemaker_nova"})
OPENAI_GENERIC = frozenset({"custom_openai"})  # OpenAI-compatible by definition
KIND = {"password": "secret", "upload": "json", "select": "select"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _host(url: str | None) -> str:
    return (urlsplit(url).hostname or "") if url else ""


def _local(url: str | None) -> bool:
    h = _host(url)
    if h in ("localhost", "") or h.endswith(".local"):
        return bool(url)
    try:
        return not ipaddress.ip_address(h).is_global
    except ValueError:
        return False


def match(pid: str, row: dict[str, Any], md: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """models.dev provider for a LiteLLM provider: same normalised id, same key env var, same api host, then a
    normalised prefix of at least 5 letters (`nvidia` / `nvidia_nim`)."""
    n = _norm(pid)
    by_norm = {_norm(k): v for k, v in md.items()}
    if n in by_norm:
        return by_norm[n]
    env = row.get("api_key_env")
    host = _host(row.get("base_url"))
    for v in md.values():
        if env and env in (v.get("env") or []):
            return v
        if host and host == _host(v.get("api")):
            return v
    for k, v in sorted(by_norm.items()):
        if min(len(k), len(n)) >= 5 and (k.startswith(n) or n.startswith(k)):
            return v
    return None


def _kind(f: dict[str, Any]) -> str:
    t = str(f.get("field_type") or "text")
    if t == "textarea":
        return "json" if "credential" in f["key"] else "secret"
    if t in KIND:
        return KIND[t]
    ph = str(f.get("placeholder") or "")
    if f["key"] == "api_base" or f["key"].endswith(("_endpoint", "_url")) or ph.startswith("http"):
        return "url"
    return "text"


def fields(pid: str, row: dict[str, Any], base: str | None) -> list[ConnectField]:
    raw = [f for f in row.get("fields") or [] if f.get("key") not in AMBIENT]
    if row.get("fields") is None:  # LiteLLM has no form for it: an API key, and the endpoint when there is no default
        raw = [{"key": "api_key", "label": "API Key", "field_type": "password", "required": True}]
        if not base:
            raw.insert(0, {"key": "api_base", "label": "API Base", "field_type": "text", "required": True})
    out: list[ConnectField] = []
    for f in raw:
        key = str(f["key"])
        if not re.fullmatch(r"[a-z0-9_]+", key):
            continue
        required = bool(f.get("required"))
        if key == "api_base" and (pid in SELF_HOSTED or _local(base) or (not base and row.get("openai_compatible"))):
            required = True
        hint = f.get("tooltip") or (f"For example {f['placeholder']}" if f.get("placeholder") else None)
        out.append(
            ConnectField(
                name=key,
                label=re.sub(r"\s*\(optional\)\s*$", "", str(f.get("label") or key), flags=re.I),
                kind=_kind(f),  # type: ignore[arg-type]
                required=required,
                hint=str(hint)[:300] if hint else None,
                options=[str(o) for o in f["options"]] if f.get("options") else None,
            )
        )
    secrets = [f for f in out if f.kind in ("secret", "json")]
    if len(secrets) == 1 and not any(f.name == "api_base" and f.required for f in out):
        out = [f.model_copy(update={"required": True}) if f is secrets[0] else f for f in out]
    if pid in ENDPOINT_MODEL:
        out.insert(0, ConnectField(name="model", label="Endpoint name", kind="text", required=True))
    return out


def require_secret(d: Definition) -> bool:
    """With no base URL to enter, at least one secret must be filled in."""
    return not d.needs_base_url and any(f.kind in ("secret", "json") for f in d.form)


def _taken(handwritten: dict[str, Definition]) -> set[str]:
    out = set()
    for d in handwritten.values():
        if d.plan in DOLLAR_PLANS:
            out |= {
                d.deployment.model_prefix,
                d.deployment.custom_llm_provider or d.deployment.litellm_model.split("/")[0],
            }
    return out


def _chat(pid: str, row: dict[str, Any]) -> bool:
    return bool(row.get("chat")) and not pid.startswith("text-completion-") and not pid.endswith("_text")


def generate(
    litellm: dict[str, Any],
    models_dev: dict[str, dict[str, Any]],
    handwritten: dict[str, Definition],
    priced: set[str] | None = None,
) -> dict[str, Definition]:
    """Generated definitions by id (sorted). Same inputs -> same output. `priced`: the model prefixes with a catalog
    price (None: no catalog, nobody is asked for a price)."""
    taken = _taken(handwritten)
    claimed = set(handwritten) | {d.deployment.model_prefix for d in handwritten.values()}
    out: dict[str, Definition] = {}
    for pid, row in sorted((litellm.get("providers") or {}).items()):
        if pid in SKIP or pid in taken or not _chat(pid, row):
            continue
        md = match(pid, row, models_dev) or {}
        api = md.get("api") if isinstance(md.get("api"), str) and "${" not in md["api"] else None
        base = row.get("base_url") or api
        did = re.sub(r"[^a-z0-9_]", "_", pid.lower())
        if did in claimed:
            did = f"{did}_api"
        env = row.get("api_key_env") or next(iter(md.get("env") or []), None)
        form = fields(pid, row, base)
        own_base = any(f.name == "api_base" and f.required for f in form)
        if own_base and priced is not None and pid not in priced:
            form += PRICE_FIELDS
        # OpenAI-style `/models` at the known endpoint: asked only when the catalog has no model of the provider
        models = (
            {"url": base.rstrip("/") + "/models"}
            if row.get("openai_compatible") and base and base.startswith("https://") and not own_base
            else None
        )
        d = parse(
            {
                **({"models": models} if models else {}),
                "id": did,
                "version": 1,
                "name": NAMES.get(pid) or str(md.get("name") or row.get("display_name") or pid),
                "family": did,
                "login": "api_key",
                "plan": "metered",
                "deployment": {"modelPrefix": pid, "litellmModel": f"{pid}/*"},
                "generated": True,
                "fields": [f.model_dump(by_alias=True, exclude_none=True) for f in form],
                "keyHint": f"Your {env}" if env else None,
                "modelsFromBase": (bool(row.get("openai_compatible")) or pid in OPENAI_GENERIC) and own_base,
                "fieldsSource": SOURCE if row.get("fields") is not None else "default (LiteLLM has no form)",
            }
        )
        out[did] = d
    return out
