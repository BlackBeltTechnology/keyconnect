"""WP-gateway L1: catalog rules (normalise models.dev, validate a download, field bounds, merge to LiteLLM)."""

import pytest
from keyconnect_api.catalog import rules


def md(models: dict[str, dict]) -> dict:
    """models.dev api.json shape from {"provider/model": {...}}."""
    out: dict = {}
    for pid, m in models.items():
        prov, mid = pid.split("/", 1)
        out.setdefault(prov, {"id": prov, "models": {}})["models"][mid] = {"id": mid, **m}
    return out


def entry(inp=3.0, out=15.0, ctx=200_000, **kw) -> rules.Entry:
    return rules.Entry(input=inp, output=out, context=ctx, max_output=8192, **kw)


def many(n: int, **kw) -> dict[str, rules.Entry]:
    return {f"p/m{i}": entry(**kw) for i in range(n)}


def test_normalise_models_dev():
    raw = md(
        {
            "anthropic/claude-sonnet-4-5": {
                "reasoning": True,
                "cost": {"input": 3, "output": 15, "cache_read": 0.3},
                "limit": {"context": 200000, "output": 64000},
                "modalities": {"input": ["text", "image", "pdf"]},
            }
        }
    )
    e = rules.normalise(raw)["anthropic/claude-sonnet-4-5"]
    assert (e.input, e.output, e.cache_read, e.context, e.max_output) == (3, 15, 0.3, 200000, 64000)
    assert e.reasoning and e.inputs == ("text", "image", "pdf")


@pytest.mark.parametrize("bad", [[], {"p": {"models": []}}, {"p": {"models": {"m": {"cost": "x"}}}}, "x"])
def test_schema_invalid_download_rejected(bad):
    with pytest.raises(rules.Invalid):
        rules.normalise(bad)


@pytest.mark.parametrize("n,ok", [(999, False), (1000, True)])
def test_first_run_needs_1000_models(n, ok):
    """#E152."""
    assert rules.validate(many(n), None).accepted is ok


@pytest.mark.parametrize("missing,ok", [(100, True), (101, False)])
def test_mass_disappearance(missing, ok):
    """#E149: more than 10% of the last accepted copy's models gone rejects the whole copy."""
    new = many(1000)
    for i in range(missing):
        del new[f"p/m{i}"]
    assert rules.validate(new, many(1000)).accepted is ok


@pytest.mark.parametrize("changed,ok", [(250, True), (251, False)])
def test_mass_change(changed, ok):
    """#E150: more than 25% of entries changing price or context rejects the whole copy."""
    new = many(1000)
    for i in range(changed):
        new[f"p/m{i}"] = entry(inp=4.0) if i % 2 else entry(ctx=100_000)
    assert rules.validate(new, many(1000)).accepted is ok


def test_accept_next_overrides_thresholds_once():
    new = many(1000, inp=9.0)
    v = rules.validate(new, many(1000), accept_next=True)
    assert v.accepted and v.used_accept_next
    assert not rules.validate(new, many(1000)).accepted


def test_field_bounds_keep_last_good_value():
    """#E154: price must be >= 0 and < 1000 USD/M; context <= 10,000,000; a failing field keeps last good."""
    last = {f"p/{n}": entry(inp=3.0) for n in ("neg", "zero", "high", "top", "c10m", "c10m1")}
    new = {
        "p/neg": entry(inp=-0.01),
        "p/zero": entry(inp=0.0),
        "p/high": entry(inp=999.99),
        "p/top": entry(inp=1000.0),
        "p/c10m": entry(ctx=10_000_000),
        "p/c10m1": entry(ctx=10_000_001),
    }
    got, events = rules.apply_bounds(new, last)
    assert got["p/neg"].input == 3.0 and got["p/top"].input == 3.0
    assert got["p/zero"].input == 0.0 and got["p/high"].input == 999.99
    assert got["p/c10m"].context == 10_000_000 and got["p/c10m1"].context == 200_000
    assert {(e.model_id, e.kind) for e in events if e.kind == "field_rejected"} == {
        ("p/neg", "field_rejected"),
        ("p/top", "field_rejected"),
        ("p/c10m1", "field_rejected"),
    }


def test_new_model_with_bad_field_gets_none():
    got, _ = rules.apply_bounds({"p/new": entry(inp=5000.0)}, {})
    assert got["p/new"].input is None


def test_big_change_applied_and_logged_above_50_percent():
    """#E155: 3 -> 4.50 (+50%), 4.51, 1.49: all applied; events only for 4.51 and 1.49."""
    last = {"p/a": entry(inp=3.0), "p/b": entry(inp=3.0), "p/c": entry(inp=3.0)}
    new = {"p/a": entry(inp=4.50), "p/b": entry(inp=4.51), "p/c": entry(inp=1.49)}
    got, events = rules.apply_bounds(new, last)
    assert [got[k].input for k in ("p/a", "p/b", "p/c")] == [4.50, 4.51, 1.49]
    big = [(e.model_id, e.field, e.old, e.new) for e in events if e.kind == "big_change"]
    assert big == [("p/b", "input", 3.0, 4.51), ("p/c", "input", 3.0, 1.49)]


def test_merge_models_dev_wins_over_openrouter():
    """#E148: models.dev 3 USD/M, OpenRouter 2 USD/M -> served 0.000003 USD/token."""
    served, _ = rules.merge({}, {"p/m": entry(inp=3.0)}, {"p/m": entry(inp=2.0), "p/gap": entry(inp=2.0)})
    assert served["p/m"]["input_cost_per_token"] == pytest.approx(0.000003)
    assert served["p/gap"]["input_cost_per_token"] == pytest.approx(0.000002)  # gap filled from OpenRouter


def test_merge_keeps_litellm_only_fields():
    """#E156: bundled cache-read price + supports_reasoning false; models.dev reasoning true, no cache price."""
    bundled = {
        "claude-x": {"litellm_provider": "anthropic", "cache_read_input_token_cost": 3e-7, "supports_reasoning": False}
    }
    served, _ = rules.merge(bundled, {"anthropic/claude-x": entry(reasoning=True)}, {})
    e = served["anthropic/claude-x"]
    assert e["supports_reasoning"] is True and e["cache_read_input_token_cost"] == 3e-7
    assert e["litellm_provider"] == "anthropic" and e["max_input_tokens"] == 200_000


def test_merge_base_price_change_on_tiered_model_keeps_tiers_and_logs():
    bundled = {
        "anthropic/claude-x": {
            "litellm_provider": "anthropic",
            "input_cost_per_token": 3e-6,
            "input_cost_per_token_above_200k_tokens": 6e-6,
        }
    }
    served, events = rules.merge(bundled, {"anthropic/claude-x": entry(inp=4.0)}, {})
    e = served["anthropic/claude-x"]
    assert e["input_cost_per_token"] == pytest.approx(4e-6) and e["input_cost_per_token_above_200k_tokens"] == 6e-6
    assert [(ev.model_id, ev.kind) for ev in events] == [("anthropic/claude-x", "tiers_kept")]


def test_merge_adds_backend_entries_for_models_served_through_another_dialect():
    # GLM is served by an `anthropic/*` deployment: LiteLLM's param check looks up `anthropic/glm-4.6`, so the served
    # map carries that key too (models.dev flags + the provider definition's), and maps reasoning_effort to thinking
    primary = {
        "zai/glm-4.6": entry(inp=0.6, reasoning=False),
        "moonshotai/kimi-k2": entry(inp=0.5, reasoning=True),
        "github-copilot/gpt-5": entry(inp=9.0, reasoning=True),
        "openai/gpt-5": entry(inp=1.25, reasoning=True),
    }
    aliases = {
        "zai": (("anthropic", {"supports_reasoning": True}),),
        "moonshotai": (("openai", {}),),
        "github-copilot": (("openai", {}),),
    }
    served, _ = rules.merge({}, primary, {}, aliases)
    glm = served["anthropic/glm-4.6"]
    assert glm["litellm_provider"] == "anthropic" and glm["supports_reasoning"] is True  # no bundled anthropic
    assert glm["input_cost_per_token"] == served["zai/glm-4.6"]["input_cost_per_token"]
    assert served["zai/glm-4.6"]["supports_reasoning"] is False  # the prefixed entry is models.dev's
    assert served["openai/kimi-k2"]["litellm_provider"] == "openai" and served["openai/kimi-k2"]["supports_reasoning"]
    assert served["openai/gpt-5"]["input_cost_per_token"] == 1.25 / 1_000_000  # a real entry is never replaced
    mapped = {"moonshot/kimi-k2", "github_copilot/gpt-5"}  # under LiteLLM's ids (LITELLM_IDS)
    assert rules.merge({}, primary, {})[0].keys() == set(primary) | mapped  # no aliases, no alias keys


# ---------------------------------------------------------------------------------------------- provider attribution
# LiteLLM expands a wildcard deployment (`anthropic/*`) to every served-map key whose `litellm_provider` is the
# deployment's provider, prefixing keys that lack it (`302ai/claude-x` -> `anthropic/302ai/claude-x`). A key may
# therefore list under a provider only when that provider serves it (staging: a Claude account expanded to 462 names).

ALIASES: dict = {
    "zai": (("anthropic", {"supports_reasoning": True}),),
    "moonshotai": (("openai", {"supports_reasoning": True}),),
    "github-copilot": (("openai", {"supports_reasoning": True}),),
    "openai": (("chatgpt", {}),),
    "google": (("kc_gemini_code_assist", {}),),
}
BASE: dict[str, dict] = {  # LiteLLM's bundled map: bare keys for the big providers, prefixed for the rest
    "claude-sonnet-4-5": {"litellm_provider": "anthropic", "mode": "chat", "input_cost_per_token": 3e-6},
    "claude-haiku-4-5": {"litellm_provider": "anthropic", "mode": "chat", "input_cost_per_token": 1e-6},
    "gpt-4.1": {"litellm_provider": "openai", "mode": "chat", "input_cost_per_token": 2e-6},
    "gemini-2.5-pro": {"litellm_provider": "vertex_ai-language-models", "mode": "chat"},
    "gemini/gemini-2.5-pro": {"litellm_provider": "gemini", "mode": "chat"},
    "chatgpt/gpt-5": {"litellm_provider": "chatgpt", "mode": "chat"},
    "together_ai/llama-4": {"litellm_provider": "together_ai", "mode": "chat", "input_cost_per_token": 1e-7},
    "azure/gpt-4.1": {"litellm_provider": "azure", "mode": "chat"},
}
CLAUDE = ("claude-sonnet-4-5", "claude-sonnet-4-5-20250929", "claude-haiku-4-5", "claude-opus-4-8")
TEXT = {"cost": {"input": 3, "output": 15}, "limit": {"context": 200000, "output": 64000}}
MODELS_DEV = md(  # api.json: the providers' own models plus resellers' and aggregators' copies of them
    {
        **{f"anthropic/{m}": TEXT for m in CLAUDE},
        **{f"{r}/claude-sonnet-4-5": TEXT for r in ("azure", "302ai", "requesty", "opencode")},
        "llmgateway/anthropic/claude-sonnet-4-5": TEXT,
        "hubris/anthropic/claude-opus-4-8": TEXT,  # nested id equal to a models.dev key processed before it
        "anthropic/claude-opus-4-8:batch": TEXT,
        "openai/gpt-4.1": TEXT,
        "openai/gpt-5": TEXT,
        "302ai/gpt-4.1": TEXT,
        "google/gemini-2.5-pro": TEXT,
        "google/gemini-3-pro": TEXT,  # new: no bundled key yet
        "google/gemini-2.5-flash-image": {**TEXT, "modalities": {"input": ["text"], "output": ["image", "text"]}},
        "google/gemini-2.5-flash-preview-tts": {**TEXT, "modalities": {"input": ["text"], "output": ["audio"]}},
        "302ai/gemini-2.5-pro": TEXT,
        "zai/glm-4.6": TEXT,
        "moonshotai/kimi-k2": TEXT,
        "github-copilot/claude-sonnet-4": TEXT,
        "deepseek/deepseek-chat": TEXT,
        "mistral/mistral-large": TEXT,
        "openrouter/anthropic/claude-sonnet-4.5": TEXT,
        "togetherai/llama-4": TEXT,
        "togetherai/llama-5": TEXT,
        "vercel/anthropic/claude-sonnet-4-5": TEXT,
    }
)
OPENROUTER = {  # `/api/v1/models`: its vendor/model ids, other spellings, routing variants, a non-text model
    "data": [
        *(
            {"id": i, "pricing": {"prompt": "0.000003", "completion": "0.000015"}}
            for i in (
                "anthropic/claude-sonnet-4.5",
                "anthropic/claude-sonnet-4.5:batch",
                "anthropic/claude-haiku-4.5:free",
                "openai/gpt-4.1",
                "openai/gpt-4.5-preview",
                "mistralai/mistral-small",
                "deepseek/deepseek-r1",
                "google/gemma-2-9b-it",
            )
        ),
        {"id": "anthropic/claude-opus-4.1", "pricing": {"prompt": "0.000015", "completion": "0.000075"}},
        {"id": "openai/dall-e-4", "architecture": {"output_modalities": ["image"]}, "pricing": {"prompt": "0"}},
    ]
}


def served_map() -> dict:
    return rules.merge(BASE, rules.normalise(MODELS_DEV), rules.normalise_openrouter(OPENROUTER), ALIASES)[0]


def expansion(served: dict, provider: str) -> set[str]:
    """LiteLLM's wildcard expansion of `<provider>/*` (`get_valid_models`: keys of the provider, prefixed)."""
    keys = [k for k, v in served.items() if v.get("litellm_provider") == provider]
    return {k if k.startswith(f"{provider}/") else f"{provider}/{k}" for k in keys}


def test_normalise_drops_models_without_text_output():
    entries = rules.normalise(MODELS_DEV)
    assert "google/gemini-2.5-flash-preview-tts" not in entries  # audio only: not a chat model
    assert "google/gemini-2.5-flash-image" in entries  # text and image: kept
    assert "openai/dall-e-4" not in rules.normalise_openrouter(OPENROUTER)


def test_merge_entries_list_only_under_the_provider_that_serves_them():
    served = served_map()
    for k, v in served.items():
        if k in BASE or "/" not in k or v.get("litellm_provider") is None:
            continue
        prov = k.split("/", 1)[0]
        assert v["litellm_provider"] == prov or k in MAPPED, k  # a reseller's copy is the reseller's
    assert served["azure/claude-sonnet-4-5"]["litellm_provider"] == "azure"
    assert served["302ai/claude-sonnet-4-5"]["litellm_provider"] == "302ai"
    assert served["hubris/anthropic/claude-opus-4-8"]["litellm_provider"] == "hubris"
    assert served["google/gemini-2.5-pro"]["litellm_provider"] == "google"  # the KeyConnect family keeps its id
    assert served["azure/gpt-4.1"]["litellm_provider"] == "azure"  # a bundled key keeps LiteLLM's provider
    assert served["openrouter/anthropic/claude-sonnet-4.5"]["litellm_provider"] == "openrouter"


MAPPED = {  # models.dev provider id != LiteLLM's: the model also under LiteLLM's id
    "gemini/gemini-3-pro": "gemini",
    "gemini/gemini-2.5-flash-image": "gemini",
    "moonshot/kimi-k2": "moonshot",
    "github_copilot/claude-sonnet-4": "github_copilot",
    "together_ai/llama-5": "together_ai",
    "vercel_ai_gateway/anthropic/claude-sonnet-4-5": "vercel_ai_gateway",
}


def test_merge_maps_models_dev_providers_to_litellm_ids():
    served = served_map()
    for k, lid in MAPPED.items():
        assert served[k]["litellm_provider"] == lid, k
    assert served["gemini/gemini-3-pro"]["input_cost_per_token"] == pytest.approx(3e-6)
    assert served["together_ai/llama-4"] == BASE["together_ai/llama-4"]  # a bundled key wins
    assert served["gemini/gemini-2.5-pro"] == BASE["gemini/gemini-2.5-pro"]
    assert served["togetherai/llama-5"]["litellm_provider"] == "togetherai"  # models.dev's key stays its own


def test_merge_drops_batch_and_routing_variants():
    served = served_map()
    assert not [k for k in served if ":" in k]
    assert not [k for k in served if "tts" in k or "dall-e" in k]


def test_merge_gap_spelling_variants_fold_into_the_providers_canonical_id():
    served = served_map()
    assert "anthropic/claude-sonnet-4.5" not in served  # models.dev has it as claude-sonnet-4-5: a duplicate
    assert served["anthropic/claude-opus-4-1"]["input_cost_per_token"] == pytest.approx(15e-6)  # a real gap
    assert "anthropic/claude-opus-4.1" not in served
    assert "openai/gpt-4.5-preview" in served  # OpenAI's own ids use dots


def test_merge_gaps_are_priced_but_listed_under_no_provider():
    # OpenRouter's `<vendor>/<model>` is the aggregator's claim, not the vendor's catalog (`deepseek/deepseek-r1`
    # is not a DeepSeek API id): LiteLLM's cost lookup treats a missing provider as a match, no wildcard lists it
    served = served_map()
    for k in ("anthropic/claude-opus-4-1", "openai/gpt-4.5-preview", "mistralai/mistral-small", "deepseek/deepseek-r1"):
        assert "litellm_provider" not in served[k], k
    assert "litellm_provider" not in served["kc_gemini_code_assist/gemma-2-9b-it"]  # alias row of a gap


def test_merge_alias_rows_stay_out_of_another_providers_wildcard():
    served = served_map()
    # cost and capability lookups still find them (LiteLLM treats a missing provider as a match)
    assert served["anthropic/glm-4.6"]["supports_reasoning"] is True
    assert "litellm_provider" not in served["anthropic/glm-4.6"]
    assert "litellm_provider" not in served["openai/kimi-k2"]
    assert "litellm_provider" not in served["openai/claude-sonnet-4"]
    assert "litellm_provider" not in served["chatgpt/gpt-4.1"]  # LiteLLM lists ChatGPT's own models
    # a backend LiteLLM has no catalog for (KeyConnect's Gemini Code Assist provider) lists the family's models
    assert served["kc_gemini_code_assist/gemini-2.5-pro"]["litellm_provider"] == "kc_gemini_code_assist"


def test_claude_account_expansion_equals_its_allowed_models():
    """Staging regression: one `anthropic/*` deployment expanded to 462 names (resellers, `:batch`, dotted ids, GLM)."""
    from keyconnect_api.accounts import allowlist

    kc_models = allowlist.parse("openai", "anthropic", {"data": [{"id": m} for m in CLAUDE]})
    assert expansion(served_map(), "anthropic") == set(kc_models)


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("openai", {"openai/gpt-4.1", "openai/gpt-5"}),
        ("chatgpt", {"chatgpt/gpt-5"}),
        ("gemini", {"gemini/gemini-2.5-pro", "gemini/gemini-3-pro", "gemini/gemini-2.5-flash-image"}),
        (
            "kc_gemini_code_assist",
            {f"kc_gemini_code_assist/{m}" for m in ("gemini-2.5-pro", "gemini-3-pro", "gemini-2.5-flash-image")},
        ),
        ("zai", {"zai/glm-4.6"}),
        ("moonshot", {"moonshot/kimi-k2"}),
        ("github_copilot", {"github_copilot/claude-sonnet-4"}),
        ("deepseek", {"deepseek/deepseek-chat"}),
        ("mistral", {"mistral/mistral-large"}),
        ("openrouter", {"openrouter/anthropic/claude-sonnet-4.5"}),
        ("together_ai", {"together_ai/llama-4", "together_ai/llama-5"}),
        ("azure", {"azure/gpt-4.1", "azure/claude-sonnet-4-5"}),
    ],
)
def test_every_family_expands_to_its_own_models(provider, expected):
    assert expansion(served_map(), provider) == expected


def _fixture(name: str) -> dict:
    import json
    from pathlib import Path

    return json.loads((Path(__file__).parent / "accounts" / "fixtures" / name).read_text())


def test_litellm_ids_cover_every_hand_written_definition():
    from keyconnect_api.accounts import definitions

    providers = _fixture("litellm_providers.json")["providers"]
    for d in definitions.shipped().values():
        prefix = d.deployment.model_prefix
        assert rules.LITELLM_IDS.get(prefix, prefix) in providers, prefix


def test_litellm_ids_drift_flags_an_unmapped_models_dev_provider_of_a_generated_definition():
    # a generated definition (LiteLLM id) matched to a models.dev provider with another id: that id must be mapped,
    # or the definition's wildcard never lists models.dev's new models
    from keyconnect_api.accounts import definitions, generated

    litellm, md_meta = _fixture("litellm_providers.json"), _fixture("models_dev_providers.json")
    unmapped = set()
    for d in generated.generate(litellm, md_meta, definitions.shipped()).values():
        pid = d.deployment.model_prefix
        hit = generated.match(pid, litellm["providers"][pid], md_meta)
        mid = next((k for k, v in md_meta.items() if v is hit), pid)
        if mid != pid and mid not in rules.LITELLM_IDS:
            unmapped.add(mid)
    assert not unmapped
    for mid, lid in rules.LITELLM_IDS.items():
        assert lid in litellm["providers"], mid
