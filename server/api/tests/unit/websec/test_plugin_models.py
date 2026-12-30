"""Plugin Models page API (design D28; admin-plugin "Models page", "Models page holds hundreds of models", "Model drawer
shows LiteLLM's model data", "Connection settings per model and per route", "Extra headers are write-only and checked";
litellm-admin "Route settings written into account deployments")."""

import json

import pytest
from keyconnect_api.accounts import crypto
from keyconnect_api.catalog import served
from keyconnect_api.db import models
from sqlalchemy import select

SONNET = {
    "max_input_tokens": 200000,
    "max_output_tokens": 64000,
    "input_cost_per_token": 3e-06,
    "output_cost_per_token": 1.5e-05,
    "cache_read_input_token_cost": 3e-07,
    "supports_vision": True,
    "supports_function_calling": True,
    "supports_reasoning": True,
    "supports_prompt_caching": True,
    "supports_pdf_input": True,
    "litellm_provider": "anthropic",
    "mode": "chat",
}
CHAT = {
    "max_input_tokens": 131072,
    "max_output_tokens": 8192,
    "input_cost_per_token": 2.7e-07,
    "output_cost_per_token": 1.1e-06,
}
SECRET = "egress-7f2c-91aa-0b3d"


@pytest.fixture
def catalog():
    served.install(
        {
            "anthropic/claude-sonnet-4-5": SONNET,
            "anthropic/claude-sonnet-4-5-20250929": SONNET,
            "deepseek/deepseek-chat": {**CHAT, "litellm_provider": "deepseek"},
            "anthropic/glm-4.6": {"max_input_tokens": 200000},  # alias entry of a catalogued backend: no provider
        }
    )
    yield
    served.install({})


@pytest.fixture
def ring(monkeypatch):
    r = crypto.KeyRing("k1", {"k1": crypto._parse(crypto.new_key_spec("k1"))[1]})
    monkeypatch.setattr("keyconnect_api.routes.plugin.models._ring", lambda: r)
    return r


@pytest.fixture
async def boss(ws, db, client, keycloak, msvc, pl, catalog, ring):
    await pl.person(db, "u-boss", "g-platform", "Ben Okafor", admin=True)
    await pl.person(db, "u-bob", "g-platform", "Bob Lindqvist")
    await pl.person(db, "u-sofia", "g-design", "Sofia Brandt")
    sonnet = ["anthropic/claude-sonnet-4-5", "anthropic/claude-sonnet-4-5-20250929"]
    await pl.account(db, "u-bob", "g-platform", "Claude Max", provider="claude", models=sonnet)
    for owner, group in (("u-sofia", "g-design"), ("u-bob", "g-platform")):
        await pl.account(
            db,
            owner,
            group,
            "DeepSeek key",
            provider="deepseek",
            family="deepseek",
            plan="metered",
            models=["deepseek/deepseek-chat"],
        )
    await pl.account(db, "u-sofia", "g-design", "GLM", provider="zai_glm", family="zai", models=["anthropic/glm-4.6"])
    return await pl.login(client, keycloak)


async def _audit(db, action):
    async with db() as s:
        return [a for a in (await s.execute(select(models.AuditEvent))).scalars() if a.action == action]


async def test_models_grouped_by_maker_with_litellm_data(boss):
    """Scenarios "Grouped by provider", "Dated versions folded", "Model details"."""
    r = await boss.get("/models")
    assert r.status_code == 200, r.text
    m = r.json()
    by = {x["id"]: x for x in m["models"]}
    s = by["anthropic/claude-sonnet-4-5"]
    assert (s["maker"], s["name"], s["base"]) == ("anthropic", "claude-sonnet-4-5", None)
    assert by["anthropic/claude-sonnet-4-5-20250929"]["base"] == "anthropic/claude-sonnet-4-5"
    assert (s["context"], s["max_output"]) == (200000, 64000)
    assert s["price"] == {"in": 3.0, "out": 15.0, "cache": 0.3}
    assert s["caps"] == {"vision": True, "tools": True, "reasoning": True, "prompt_caching": True, "pdf": True}
    assert [g["name"] for g in s["groups"]] == ["platform"] and s["routes"] == ["claude"]
    assert s["served"] == {"claude": {"accounts": 1, "groups": ["platform"]}}
    assert by["anthropic/glm-4.6"]["maker"] == "zai"  # no litellm_provider: the serving account's family
    assert m["makers"]["anthropic"] == "Anthropic" and m["makers"]["zai"] == "Z.ai"
    rt = m["routes"]
    assert (rt["claude"]["kind"], rt["claude"]["headers_allowed"]) == ("subscription", False)
    assert (rt["deepseek"]["kind"], rt["deepseek"]["headers_allowed"]) == ("api", True)
    assert rt["deepseek"]["accounts"] == 2 and sorted(rt["deepseek"]["groups"]) == ["design", "platform"]
    assert rt["deepseek"]["settings"] == {"headers": []}
    assert rt["claude"]["own_headers"] == [] and rt["claude"]["litellm"]
    assert m["gateway"] == {"timeout": 600, "stream_timeout": 120}
    for leaked in ("u-bob", "kc-", "@"):
        assert leaked not in json.dumps(rt)


async def test_model_settings_bounds_mirror_and_audit(boss, db, redis):
    """Scenarios "Slow reasoning model", "Out-of-range timeout refused"; source "LiteLLM plugin"."""
    path = "/model-settings/anthropic/claude-sonnet-4-5"
    assert (await boss.send("PUT", path, {"stream_timeout": 300}, csrf=False)).status_code == 403
    for body, field, msg in (
        ({"stream_timeout": 700}, "stream_timeout", "At most 600 s."),
        ({"timeout": 20}, "timeout", "At least 30 s."),
        ({"timeout": 60, "stream_timeout": 90}, "stream_timeout", "At most the whole-answer timeout."),
    ):
        bad = await boss.send("PUT", path, body)
        assert (
            bad.status_code == 400 and bad.json()["error"]["message"] == msg and bad.json()["error"]["field"] == field
        )
    assert (await boss.send("PUT", "/model-settings/anthropic/nope", {"timeout": 60})).status_code == 404
    r = await boss.send("PUT", path, {"stream_timeout": 300})
    assert r.status_code == 200, r.text
    assert json.loads(await redis.get("kc:cfg:model_settings")) == {
        "anthropic/claude-sonnet-4-5": {"stream_timeout": 300}
    }
    assert (await boss.get("/models")).json()["model_settings"] == {
        "anthropic/claude-sonnet-4-5": {"stream_timeout": 300}
    }
    (ev,) = await _audit(db, "model_settings.set")
    assert (ev.source, ev.object_id, ev.before, ev.after) == (
        "LiteLLM plugin",
        "anthropic/claude-sonnet-4-5",
        None,
        {"stream_timeout": 300},
    )
    assert (await boss.send("DELETE", path)).status_code == 200
    assert json.loads(await redis.get("kc:cfg:model_settings")) == {}
    (ev,) = await _audit(db, "model_settings.clear")
    assert ev.before == {"stream_timeout": 300}


@pytest.mark.parametrize("path", ["/model-settings/anthropic/claude-sonnet-4-5", "/route-settings/deepseek"])
async def test_a_save_never_overwrites_someone_elses(boss, path):
    """ "Two admins change the same timeouts": the second save names what it was based on and gets 409."""
    none = {"headers": []} if "route" in path else {}
    assert (await boss.send("PUT", path, {"timeout": 300, "was": none})).status_code == 200
    late = await boss.send("PUT", path, {"timeout": 90, "was": none})
    assert late.status_code == 409 and late.json()["error"]["message"] == "Changed by someone else, reload"
    assert (await boss.send("DELETE", path, {"was": none})).status_code == 409
    assert (await boss.send("PUT", path, {"timeout": 90, "was": {"timeout": 300, **none}})).status_code == 200
    assert (await boss.send("DELETE", path, {"was": {"timeout": 90, **none}})).status_code == 200
    gone = await boss.send("DELETE", path, {"was": {"timeout": 90, **none}})
    assert gone.status_code == 409


async def test_route_headers_write_only_pushed_and_audited(boss, db, msvc):
    """Scenarios "Egress token kept secret", "Saved route settings reach every account"."""
    body = {"timeout": 300, "stream_timeout": 60, "headers": {"X-Egress-Token": SECRET}}
    r = await boss.send("PUT", "/route-settings/deepseek", body)
    assert r.status_code == 200, r.text
    assert SECRET not in r.text and r.json() == {"timeout": 300, "stream_timeout": 60, "headers": ["X-Egress-Token"]}
    pushed = [b for b in msvc.writes("/model/update") if "extra_headers" in (b.get("litellm_params") or {})]
    assert len(pushed) == 2  # both DeepSeek accounts
    for b in pushed:
        assert b["litellm_params"] == {
            "timeout": 300,
            "stream_timeout": 60,
            "extra_headers": {"X-Egress-Token": SECRET},
        }
    page = (await boss.get("/models")).text
    assert SECRET not in page and '"X-Egress-Token"' in page
    async with db() as s:
        stored = await s.get(models.Setting, "plugin.route_settings")
    assert SECRET not in json.dumps(stored.value)
    (ev,) = await _audit(db, "route_settings.set")
    assert ev.after == {"timeout": 300, "stream_timeout": 60, "headers": ["X-Egress-Token"]} and SECRET not in repr(
        ev.after
    )

    # keep (null) the token, add one header, then remove the token
    r = await boss.send(
        "PUT", "/route-settings/deepseek", {"headers": {"X-Egress-Token": None, "X-Cost-Center": "plat"}}
    )
    assert r.json()["headers"] == ["X-Cost-Center", "X-Egress-Token"]
    last = msvc.writes("/model/update")[-1]["litellm_params"]
    assert last["extra_headers"] == {"X-Egress-Token": SECRET, "X-Cost-Center": "plat"}
    assert (last["timeout"], last["stream_timeout"]) == (600, 120)  # cleared: back to the gateway values
    r = await boss.send("PUT", "/route-settings/deepseek", {"headers": {"X-Cost-Center": None}})
    assert r.json()["headers"] == ["X-Cost-Center"]
    assert (await boss.send("PUT", "/route-settings/deepseek", {"headers": {"X-New": None}})).status_code == 400


async def test_route_header_names_and_routes_checked(boss):
    """Scenarios "Credential header refused", "Header KeyConnect sets refused", "Header on a subscription route
    refused"."""
    cases = [
        ("deepseek", "authorization", "KeyConnect sets the key. This header can't be added."),
        ("deepseek", "X-Api-Key", "KeyConnect sets the key. This header can't be added."),
        ("deepseek", "Anthropic-Beta", "KeyConnect or LiteLLM sets this header."),
        ("deepseek", "x-forwarded-for", "KeyConnect or LiteLLM sets this header."),
        ("deepseek", "X-LiteLLM-Tags", "KeyConnect or LiteLLM sets this header."),
        ("deepseek", "bad name", "Use letters, digits and dashes, up to 64."),
        ("claude", "X-Title", "Subscription sign-ins send only what the provider's own app sends."),
    ]
    for route, name, msg in cases:
        r = await boss.send("PUT", f"/route-settings/{route}", {"headers": {name: "v1"}})
        assert r.status_code == 400 and r.json()["error"]["message"] == msg, (name, r.text)
    bad = await boss.send("PUT", "/route-settings/deepseek", {"headers": {"X-Ok": "line\nbreak"}})
    assert bad.json()["error"]["message"] == "1 to 1024 visible characters, no line breaks."
    many = {f"X-H{i}": "v" for i in range(11)}
    assert (await boss.send("PUT", "/route-settings/deepseek", {"headers": many})).json()["error"][
        "message"
    ] == "At most 10 headers."
    assert (await boss.send("PUT", "/route-settings/nope", {"timeout": 60})).status_code == 404
    ok = await boss.send("PUT", "/route-settings/claude", {"timeout": 300})  # timeouts are fine on subscriptions
    assert ok.status_code == 200 and ok.json() == {"timeout": 300, "headers": []}


async def test_route_settings_cleared(boss, db):
    await boss.send("PUT", "/route-settings/deepseek", {"timeout": 300, "headers": {"X-Egress-Token": SECRET}})
    assert (await boss.send("DELETE", "/route-settings/deepseek")).status_code == 200
    assert (await boss.get("/models")).json()["routes"]["deepseek"]["settings"] == {"headers": []}
    (ev,) = await _audit(db, "route_settings.clear")
    assert ev.before == {"timeout": 300, "headers": ["X-Egress-Token"]}


async def test_no_secret_in_any_audit_row_and_writes_are_rate_limited(boss, db):
    """Scenario "Egress token kept secret" (audit rows hold names only); "Write burst" for the Models writes."""
    await boss.send("PUT", "/route-settings/deepseek", {"headers": {"X-Egress-Token": SECRET}})
    await boss.send("PUT", "/route-settings/deepseek", {"headers": {"X-Egress-Token": SECRET}, "timeout": 300})
    async with db() as s:
        rows = (await s.execute(select(models.AuditEvent))).scalars().all()
    assert rows and not any(SECRET in json.dumps([r.before, r.after, r.object_id]) for r in rows)
    for _ in range(58):
        assert (
            await boss.send("PUT", "/model-settings/anthropic/claude-sonnet-4-5", {"timeout": 60})
        ).status_code == 200
    r = await boss.send("PUT", "/model-settings/anthropic/claude-sonnet-4-5", {"timeout": 60})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
