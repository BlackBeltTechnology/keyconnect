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
    assert glm["litellm_provider"] == "anthropic" and glm["supports_reasoning"] is True
    assert glm["input_cost_per_token"] == served["zai/glm-4.6"]["input_cost_per_token"]
    assert served["zai/glm-4.6"]["supports_reasoning"] is False  # the prefixed entry is models.dev's
    assert served["openai/kimi-k2"]["litellm_provider"] == "openai" and served["openai/kimi-k2"]["supports_reasoning"]
    assert served["openai/gpt-5"]["input_cost_per_token"] == 1.25 / 1_000_000  # a real entry is never replaced
    assert rules.merge({}, primary, {})[0].keys() == set(primary)  # no aliases, no extra keys
