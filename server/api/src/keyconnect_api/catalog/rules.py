"""Catalog rules, pure (gateway-runtime: hourly catalog, download validation, field bounds, merge rule).

`normalise` turns models.dev `api.json` into `Entry`s keyed by provider-prefixed id (prices USD per million
tokens); `validate` accepts or rejects a whole download against the last accepted copy; `apply_bounds`
keeps the last good value of each out-of-bounds field and reports big changes; `merge` overlays the entries
on the LiteLLM base map (per-token prices), models.dev winning, OpenRouter filling gaps only.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

FIRST_RUN_MIN = 1000
MAX_GONE = 0.10
MAX_CHANGED = 0.25
PRICE_MAX = 1000.0  # USD per million tokens, exclusive
TOKENS_MAX = 10_000_000
BIG_CHANGE = 0.50
PRICE_FIELDS = ("input", "output", "cache_read")
TOKEN_FIELDS = ("context", "max_output")
INPUT_FLAGS = {"image": "supports_vision", "pdf": "supports_pdf_input", "audio": "supports_audio_input"}


class Invalid(ValueError):
    """The download fails the expected schema."""


@dataclass(frozen=True)
class Entry:
    input: float | None = None  # USD per million tokens
    output: float | None = None
    context: int | None = None
    max_output: int | None = None
    cache_read: float | None = None
    reasoning: bool = False
    inputs: tuple[str, ...] = ("text",)


@dataclass(frozen=True)
class Event:
    """One `catalog_events` row: big_change | field_rejected | tiers_kept."""

    model_id: str
    field: str
    kind: str
    old: Any = None
    new: Any = None


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    reason: str = ""
    used_accept_next: bool = False
    events: list[Event] = field(default_factory=list)


def _num(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise Invalid(f"not a number: {v!r}")
    return float(v)


def normalise(raw: Any) -> dict[str, Entry]:
    if not isinstance(raw, dict) or not raw:
        raise Invalid("top level is not a non-empty object")
    out: dict[str, Entry] = {}
    for prov, p in raw.items():
        models = p.get("models") if isinstance(p, dict) else None
        if not isinstance(models, dict):
            raise Invalid(f"provider {prov}: models is not an object")
        for mid, m in models.items():
            if not isinstance(m, dict):
                raise Invalid(f"{prov}/{mid}: not an object")
            cost, limit = m.get("cost") or {}, m.get("limit") or {}
            mods = (m.get("modalities") or {}).get("input") or ["text"]
            if not isinstance(cost, dict) or not isinstance(limit, dict) or not isinstance(mods, list):
                raise Invalid(f"{prov}/{mid}: bad cost, limit or modalities")
            if not _text_out((m.get("modalities") or {}).get("output")):
                continue
            ctx, mo = _num(limit.get("context")), _num(limit.get("output"))
            out[f"{prov}/{mid}"] = Entry(
                input=_num(cost.get("input")),
                output=_num(cost.get("output")),
                context=int(ctx) if ctx is not None else None,
                max_output=int(mo) if mo is not None else None,
                cache_read=_num(cost.get("cache_read")),
                reasoning=bool(m.get("reasoning")),
                inputs=tuple(str(x) for x in mods),
            )
    return out


def _text_out(outs: Any) -> bool:
    """A chat model answers in text: a model whose listed outputs lack text (TTS, image, video, music) is not one."""
    return not isinstance(outs, list) or not outs or "text" in outs


def provider_meta(raw: Any) -> dict[str, dict[str, Any]]:
    """models.dev provider metadata for the generated provider definitions: {id: {name, env, api, doc}}."""
    out: dict[str, dict[str, Any]] = {}
    for prov, p in (raw if isinstance(raw, dict) else {}).items():
        if not isinstance(p, dict):
            continue
        env = p.get("env")
        out[str(prov)] = {
            "name": str(p["name"]) if isinstance(p.get("name"), str) else None,
            "env": [str(e) for e in env] if isinstance(env, list) else [],
            "api": p["api"] if isinstance(p.get("api"), str) else None,
            "doc": p["doc"] if isinstance(p.get("doc"), str) else None,
        }
    return out


def _per_m(v: Any) -> float | None:
    """OpenRouter price (USD per token, a decimal string) -> USD per million tokens; negative = variable."""
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError) as e:
        raise Invalid(f"not a price: {v!r}") from e
    return round(f * 1_000_000, 9) if f >= 0 else None


def normalise_openrouter(raw: Any) -> dict[str, Entry]:
    """OpenRouter `/api/v1/models` (`{"data": [...]}`) -> entries keyed by its `provider/model` id."""
    data = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(data, list):
        raise Invalid("data is not a list")
    out: dict[str, Entry] = {}
    for m in data:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str) or "/" not in m["id"]:
            raise Invalid(f"bad model row: {m!r:.80}")
        price, top = m.get("pricing") or {}, m.get("top_provider") or {}
        mods = (m.get("architecture") or {}).get("input_modalities") or ["text"]
        if not _text_out((m.get("architecture") or {}).get("output_modalities")):
            continue
        ctx, mo = _num(m.get("context_length")), _num(top.get("max_completion_tokens"))
        out[m["id"]] = Entry(
            input=_per_m(price.get("prompt")),
            output=_per_m(price.get("completion")),
            context=int(ctx) if ctx is not None else None,
            max_output=int(mo) if mo is not None else None,
            cache_read=_per_m(price.get("input_cache_read")),
            reasoning="reasoning" in (m.get("supported_parameters") or []),
            inputs=tuple(str(x) for x in mods),
        )
    return out


def _changed(a: Entry, b: Entry) -> bool:
    return (a.input, a.output, a.context) != (b.input, b.output, b.context)


def validate(new: dict[str, Entry], last: dict[str, Entry] | None, accept_next: bool = False) -> Verdict:
    """Whole-copy check against the last accepted models.dev copy (None = first run)."""
    if last is None:
        if len(new) < FIRST_RUN_MIN:
            return Verdict(False, f"first run lists {len(new)} models, needs {FIRST_RUN_MIN}")
        return Verdict(True)
    gone = sum(1 for k in last if k not in new) / len(last)
    changed = sum(1 for k, e in last.items() if k in new and _changed(e, new[k])) / len(last)
    if gone > MAX_GONE or changed > MAX_CHANGED:
        why = f"{gone:.1%} of models gone, {changed:.1%} changed"
        return Verdict(True, why, used_accept_next=True) if accept_next else Verdict(False, why)
    return Verdict(True)


def _in_bounds(name: str, v: float | int | None) -> bool:
    if v is None:
        return True
    if name in PRICE_FIELDS:
        return 0 <= v < PRICE_MAX
    return 0 < v <= TOKENS_MAX


def apply_bounds(new: dict[str, Entry], last: dict[str, Entry]) -> tuple[dict[str, Entry], list[Event]]:
    out: dict[str, Entry] = {}
    events: list[Event] = []
    for k, e in new.items():
        prev = last.get(k)
        fix: dict[str, Any] = {}
        for name in (*PRICE_FIELDS, *TOKEN_FIELDS):
            v, old = getattr(e, name), getattr(prev, name) if prev else None
            if not _in_bounds(name, v):
                fix[name] = old
                events.append(Event(k, name, "field_rejected", old, v))
            elif old and v is not None and name in ("input", "output", "context") and abs(v - old) / old > BIG_CHANGE:
                events.append(Event(k, name, "big_change", old, v))
        out[k] = replace(e, **fix) if fix else e
    return out, events


def _per_tok(v: float | None) -> float | None:
    return v / 1_000_000 if v is not None else None


Aliases = Mapping[str, tuple[tuple[str, Mapping[str, bool]], ...]]


def merge(
    base: dict[str, dict[str, Any]], primary: dict[str, Entry], gaps: dict[str, Entry], aliases: Aliases | None = None
) -> tuple[dict[str, dict[str, Any]], list[Event]]:
    """Served map = LiteLLM base map overlaid with models.dev (`primary`), OpenRouter (`gaps`) only for ids
    models.dev lacks. LiteLLM-only fields (tiers, cache prices) are kept.

    `aliases`: model prefix -> (LiteLLM backend provider, capability flags) of deployments that serve the prefix's
    models through another provider's dialect (Z.ai GLM on `anthropic/*`). LiteLLM looks such a model up as
    `<backend>/<model>`, so each one also gets that entry (the flags win), unless the key already exists.

    Provider attribution: LiteLLM expands a wildcard deployment (`anthropic/*`) to every key whose
    `litellm_provider` is its provider. A new key `<p>/<model>` is therefore `p`'s (a reseller's copy of a Claude
    model is the reseller's, never `anthropic`), a bundled key keeps LiteLLM's provider, `:batch` ids are dropped,
    OpenRouter ids are folded to the provider's canonical spelling (`canonical_gaps`) and carry no provider (an
    aggregator's claim, not the provider's catalog: a missing provider still matches LiteLLM's cost lookup but lists
    under no wildcard), and so does an alias row of a gap or of a backend LiteLLM has a catalog of (`anthropic`,
    `openai`, `chatgpt`). A models.dev provider whose LiteLLM id differs (`LITELLM_IDS`: `google` -> `gemini`) keeps
    its own key (the KeyConnect family) and also gets `<litellm id>/<model>` under LiteLLM's id, so that provider's
    wildcard lists the new model; a bundled key wins."""
    served = {k: dict(v) for k, v in base.items()}
    events: list[Event] = []
    primary = {k: e for k, e in primary.items() if not k.endswith(BATCH)}
    gaps = canonical_gaps(gaps, primary, base)
    for k, e in [*primary.items(), *gaps.items()]:
        prov, _, bare = k.partition("/")
        cur = served.get(k) or served.get(bare) or {}
        row = dict(cur)
        if k in base or k in primary:
            row["litellm_provider"] = base[k].get("litellm_provider", prov) if k in base else prov
        else:
            row.pop("litellm_provider", None)
        tiers = [f for f in cur if "_above_" in f]
        for src, dst in (
            (_per_tok(e.input), "input_cost_per_token"),
            (_per_tok(e.output), "output_cost_per_token"),
            (e.context, "max_input_tokens"),
            (e.max_output, "max_output_tokens"),
        ):
            if src is not None:
                if dst.endswith("cost_per_token") and tiers and cur.get(dst) not in (None, src):
                    events.append(Event(k, dst, "tiers_kept", cur.get(dst), src))
                row[dst] = src
        if e.cache_read is not None and "cache_read_input_token_cost" not in cur:
            row["cache_read_input_token_cost"] = _per_tok(e.cache_read)
        row["supports_reasoning"] = e.reasoning
        for kind, flag in INPUT_FLAGS.items():
            row[flag] = kind in e.inputs
        row.setdefault("mode", "chat")
        served[k] = row
    for k in primary:
        prov, _, bare = k.partition("/")
        lid = LITELLM_IDS.get(prov)
        if lid and (base.get(bare) or {}).get("litellm_provider") != lid:
            served.setdefault(f"{lid}/{bare}", {**served[k], "litellm_provider": lid})
    catalogued = {v.get("litellm_provider") for v in base.values() if isinstance(v, dict)}
    for k in [*primary, *gaps]:
        prov, _, bare = k.partition("/")
        for backend, flags in (aliases or {}).get(prov, ()):
            row = {**served[k], "litellm_provider": backend, **flags}
            if backend in catalogued or "litellm_provider" not in served[k]:
                del row["litellm_provider"]
            served.setdefault(f"{backend}/{bare}", row)
    return served, events


# models.dev provider id -> LiteLLM provider id, where they differ (hand-kept; a provider definition's models.dev
# provider missing here is flagged by the drift test in tests/unit/test_gateway_catalog.py)
LITELLM_IDS = {
    "alibaba": "qwencloud",
    "alibaba-cn": "dashscope",
    "amazon-bedrock": "bedrock",
    "cloudflare-workers-ai": "cloudflare",
    "digitalocean": "gradient_ai",
    "fireworks-ai": "fireworks_ai",
    "friendli": "friendliai",
    "github-copilot": "github_copilot",
    "google": "gemini",
    "google-vertex": "vertex_ai",
    "google-vertex-anthropic": "vertex_ai",
    "lmstudio": "lm_studio",
    "moonshotai": "moonshot",
    "novita-ai": "novita",
    "nvidia": "nvidia_nim",
    "togetherai": "together_ai",
    "vercel": "vercel_ai_gateway",
    "xiaomi": "xiaomi_mimo",
}


BATCH = ":batch"
_DOT = re.compile(r"(?<!\d)(\d)\.(\d)(?!\d)")
_DASH = re.compile(r"(?<!\d)\d-\d(?!\d)")


def canonical_gaps(
    gaps: dict[str, Entry], primary: dict[str, Entry], base: dict[str, dict[str, Any]]
) -> dict[str, Entry]:
    """OpenRouter entries that fill a gap, keyed by the provider's own spelling. OpenRouter routing variants
    (`:batch`, `:free`, `:thinking`, ...) are never a provider's id and are dropped. A version written with a dot
    (`claude-haiku-4.5`) takes the provider's separator (most of its known ids: Anthropic `4-5`, OpenAI `4.1`); an id
    the provider already lists in either spelling is a duplicate, not a gap."""
    known: dict[str, set[str]] = {}
    for k, v in base.items():
        prov, sep, bare = k.partition("/")
        if not sep:
            prov, bare = str((v if isinstance(v, dict) else {}).get("litellm_provider") or ""), k
        known.setdefault(prov, set()).add(bare)
    for k in primary:
        prov, _, bare = k.partition("/")
        known.setdefault(prov, set()).add(bare)
    out: dict[str, Entry] = {}
    for k, e in gaps.items():
        prov, _, bare = k.partition("/")
        if ":" in k:
            continue
        ids = known.get(prov, set())
        dashed = _DOT.sub(r"\1-\2", bare)
        if bare in ids:
            key = k  # the provider's own spelling
        elif dashed in ids:
            continue  # the provider lists it in its own spelling: a duplicate
        else:
            dots, dashes = sum(bool(_DOT.search(i)) for i in ids), sum(bool(_DASH.search(i)) for i in ids)
            key = f"{prov}/{dashed}" if dashes > dots else k
        if key not in primary:
            out[key] = e
    return out
