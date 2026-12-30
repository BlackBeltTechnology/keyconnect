"""L1: generated provider definitions (subscription-accounts "Every LiteLLM provider is connectable").

The generator runs on a pinned snapshot of LiteLLM 1.109.1's provider list (`fixtures/litellm_providers.json`,
written by `keyconnect_plugin.providers.snapshot` with the network blocked) and a models.dev provider fixture.
"""

import ast
import json
import uuid
from pathlib import Path

import pytest
from keyconnect_api.accounts import connect_form, definitions, generated, keycheck, logins
from keyconnect_api.catalog import served
from keyconnect_api.db.models import Account, AccountCredential
from keyconnect_api.errors import KeyConnectError

FIX = Path(__file__).parent / "fixtures"
SNAP = json.loads((FIX / "litellm_providers.json").read_text())
MD = json.loads((FIX / "models_dev_providers.json").read_text())
HAND = definitions.shipped()
GEN = generated.generate(SNAP, MD, HAND)


def names(d):
    return [f.name for f in d.form]


def test_every_chat_provider_of_litellm_is_generated_once():
    assert SNAP["litellm_version"] == "1.109.1"
    assert len(GEN) == 117 and len(GEN) + len(HAND) == 128
    assert generated.generate(SNAP, MD, HAND) == GEN  # same inputs, same output
    assert list(GEN) == sorted(GEN)
    for d in GEN.values():
        assert d.generated and d.login == "api_key" and d.plan == "metered" and d.family == d.id, d.id
        assert d.deployment.litellm_model == f"{d.deployment.model_prefix}/*"
        assert definitions.parse(d.model_dump(by_alias=True, mode="json")) == d  # stores and reads back


def test_non_chat_and_own_login_providers_are_skipped():
    for pid in ("pg_vector", "milvus", "langfuse", "elevenlabs", "deepgram", "aws_polly", "voyage", "chatgpt"):
        assert pid not in GEN
    assert "github_copilot" not in GEN and "text_completion_openai" not in GEN and "azure_text" not in GEN


def test_hand_written_definitions_win():
    """Same LiteLLM provider as a hand-written API key: skipped; an id taken by a subscription or its family: `_api`.
    A hand-written plan does not claim its provider."""
    for pid in ("openai", "anthropic", "deepseek", "mistral", "openrouter", "zai"):
        assert pid not in GEN
    assert "gemini" not in GEN and GEN["gemini_api"].deployment.model_prefix == "gemini"
    assert GEN["gemini_api"].name == "Google AI Studio"


def test_zai_api_stands_next_to_the_zai_plan():
    """Design D3: its own family, so a conversation never moves between the two."""
    d = GEN["zai_api"]
    assert (d.name, d.family, d.plan, d.deployment.litellm_model) == ("Z.ai API", "zai_api", "metered", "zai/*")
    assert d.straightforward
    # ids are stored with accounts: only Z.ai gained one (Kimi's family is `moonshot`, its prefix is not)
    assert "moonshot" in GEN and [i for i in GEN if i.endswith("_api")] == ["gemini_api", "zai_api"]
    assert HAND["zai_glm"].name == "Z.ai GLM Coding Plan" and HAND["zai_glm"].family == "zai"


NOT_OFFERED = (
    "fal_ai gdc gradient_ai microsoft_365_copilot predibase sagemaker sagemaker_nova vertex_ai_beta vllm"
).split()


def test_providers_that_cannot_answer_are_not_offered():
    """Design D12."""
    assert not set(NOT_OFFERED) & set(GEN)
    assert {"sagemaker_chat", "hosted_vllm", "vertex_ai"} <= set(GEN)


def test_heroku_asks_for_its_address():
    assert {f.name: f.required for f in GEN["heroku"].form}["api_base"]


async def test_a_provider_that_is_not_offered_any_more_keeps_its_accounts(stored, fake_litellm, catalog, monkeypatch):
    """An installed server stored definitions for every provider it offered, and people connected them."""
    with monkeypatch.context() as m:
        m.setattr(generated, "SKIP", frozenset({"chatgpt", "github_copilot", "openai_like"}))
        old = generated.generate(SNAP, MD, HAND)
    async with stored.sessions() as s, s.begin():
        await definitions.sync_generated(s, old)

    async def public(host: str) -> list[str]:
        return ["93.184.216.34"]

    stored.resolver = public
    served.install({"vllm/m": {"litellm_provider": "vllm", "mode": "chat"}})
    a = await logins.connect_api_key(
        stored, "ben", "g-platform", "vllm", {"api_base": "https://vllm.example.com/v1", "api_key": "k"}, 5, None
    )
    async with stored.sessions() as s, s.begin():
        await definitions.sync_generated(s, GEN)
    async with stored.sessions() as s:
        d = await definitions.active(s, "vllm")
        offered = {d.id for d in await definitions.offered(s)}
    assert d is not None and not d.offered and d.deployment == old["vllm"].deployment
    assert "vllm" not in offered and "zai_api" in offered
    acc, secret = await _cred(stored, a.id)
    assert acc.status == "active" and secret["api_key"] == "k" and acc.deployment_id in fake_litellm.deployments


def test_straightforward_providers_take_one_key():
    groq = GEN["groq"]
    assert groq.straightforward and names(groq) == ["api_key"] and groq.form[0].required
    assert groq.name == "Groq" and groq.key_hint == "Your GROQ_API_KEY"  # models.dev name and env var
    assert groq.fields_source == generated.SOURCE
    assert GEN["nvidia_nim"].name == "Nvidia"  # joined by prefix
    assert GEN["together_ai"].straightforward and GEN["fireworks_ai"].name == "Fireworks AI"
    assert (
        sum(d.straightforward for d in GEN.values()) == 84
    )  # not fal_ai, gradient_ai, vertex_ai_beta, heroku; plus zai_api


def test_multi_field_providers_use_litellms_credential_fields():
    bedrock = GEN["bedrock"]
    assert not bedrock.straightforward
    assert {"aws_access_key_id", "aws_secret_access_key", "aws_region_name"} <= set(names(bedrock))
    assert not {"aws_profile_name", "aws_role_name", "aws_session_name", "aws_web_identity_token"} & set(names(bedrock))
    vertex = {f.name: f for f in GEN["vertex_ai"].form}
    assert vertex["vertex_credentials"].kind == "json" and vertex["vertex_credentials"].required
    assert vertex["vertex_project"].required and vertex["vertex_location"].required
    azure = {f.name: f for f in GEN["azure"].form}
    assert azure["api_base"].required and azure["api_base"].kind == "url" and "api_version" in azure
    watsonx = names(GEN["watsonx"])
    assert {"api_base", "api_key", "project_id"} <= set(watsonx) and GEN["watsonx"].needs_base_url
    sm = GEN["sagemaker_chat"]
    assert names(sm)[0] == "model" and sm.form[0].label == "Endpoint name" and sm.form[0].required
    assert "gigachat_auth_url" not in names(GEN["gigachat"])


def test_self_hosted_providers_need_a_base_url():
    for pid in ("ollama", "ollama_chat", "lm_studio", "hosted_vllm", "custom_openai"):
        d = GEN[pid]
        assert d.needs_base_url and not d.straightforward, pid
    assert names(GEN["ollama"]) == ["api_base"]  # no key at all
    assert not any(f.required for f in GEN["lm_studio"].form if f.name == "api_key")  # key optional


def test_models_url_only_for_a_known_public_openai_compatible_endpoint():
    assert GEN["groq"].models is not None and GEN["groq"].models.url.startswith("https://")
    assert GEN["ollama"].models is None and GEN["bedrock"].models is None
    assert GEN["custom_openai"].models_from_base and GEN["hosted_vllm"].models_from_base
    assert not GEN["ollama"].models_from_base and not GEN["groq"].models_from_base


def test_own_servers_without_a_catalog_price_ask_for_one():
    """The endpoint is the person's own and the catalog prices none of its models: both prices, required."""
    gen = generated.generate(SNAP, MD, HAND, {"ollama", "azure", "groq"})
    for pid in ("custom_openai", "hosted_vllm", "lm_studio"):
        fields = {f.name: f for f in gen[pid].form}
        assert fields["input_price_per_1m"].label == "Input price, $ per 1M tokens", pid
        assert fields["output_price_per_1m"].label == "Output price, $ per 1M tokens"
        assert all(f.required and f.hint for n, f in fields.items() if n.endswith("_per_1m"))
    for pid in ("ollama", "azure", "groq", "bedrock"):  # priced by the catalog, or the provider's own endpoint
        assert "input_price_per_1m" not in names(gen[pid]), pid


def test_generator_is_pure():
    """No LiteLLM import, no network, no environment: the generator only reads its arguments."""
    tree = ast.parse(Path(generated.__file__).read_text())
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {m for m in imported if m.split(".")[0] in ("litellm", "socket", "httpx", "os", "requests")}


# ---------------------------------------------------------------- stored, offered, connected


@pytest.fixture
async def stored(deps):
    async def resolver(host: str) -> list[str]:
        return {"ollama.example.com": ["93.184.216.34"], "lan.example.com": ["192.168.1.9"]}.get(host, [])

    deps.resolver = resolver
    async with deps.sessions() as s, s.begin():
        assert await definitions.sync_generated(s, GEN) == len(GEN)
    return deps


async def test_sync_stores_new_versions_only_on_change(stored):
    async with stored.sessions() as s, s.begin():
        assert await definitions.sync_generated(s, GEN) == 0
        changed = {"groq": GEN["groq"].model_copy(update={"name": "Groq Cloud"})}
        assert await definitions.sync_generated(s, {**GEN, **changed}) == 1
        groq = await definitions.active(s, "groq")
        assert groq is not None and groq.version == 2 and groq.name == "Groq Cloud"
        # a hand-written id is never overwritten by a generated one
        claude = GEN["groq"].model_copy(update={"id": "claude"})
        assert await definitions.sync_generated(s, {**GEN, "groq": changed["groq"], "claude": claude}) == 0
        # gone from LiteLLM's list: no longer offered, its definition still answers for connected accounts
        rest = {k: v for k, v in GEN.items() if k != "groq"}
        assert await definitions.sync_generated(s, rest) == 1
        assert "groq" not in {d.id for d in await definitions.offered(s)}
        groq = await definitions.active(s, "groq")
        assert groq is not None and groq.version == 3 and not groq.offered


async def test_offered_logins_first_then_every_api_key_provider_by_name(stored):
    async with stored.sessions() as s:
        offered = await definitions.offered(s)
    logins_ = [d.id for d in offered if d.login != "api_key"]
    assert logins_ == ["claude", "gemini", "kimi", "chatgpt", "copilot"]
    keys = [d for d in offered if d.login == "api_key"]
    assert len(keys) == 123 and [d.name.casefold() for d in keys] == sorted(d.name.casefold() for d in keys)
    assert {"deepseek", "groq", "bedrock", "zai_glm", "zai_api"} <= {d.id for d in keys}


@pytest.fixture
def catalog():
    saved = dict(served._map)
    served.install(
        {
            "groq/llama-3.1-8b-instant": {"litellm_provider": "groq", "mode": "chat", "input_cost_per_token": 5e-8},
            "groq/llama-3.3-70b": {"litellm_provider": "groq", "mode": "chat", "input_cost_per_token": 5.9e-7},
        }
    )
    yield
    served.install(saved)


async def _cred(deps, aid):
    async with deps.sessions() as s:
        a, c = await s.get(Account, aid), await s.get(AccountCredential, aid)
    return a, deps.ring.open_json(c.ciphertext, c.key_id)


async def test_connect_generated_one_key_provider(stored, fake_litellm, catalog):
    a = await logins.connect_api_key(stored, "ben", "g-platform", "groq", {"api_key": "gsk-1"}, 20, None)
    assert (
        a.plan == "metered" and a.family == "groq" and a.models == ["groq/llama-3.1-8b-instant", "groq/llama-3.3-70b"]
    )
    probe = next(b for p, b in fake_litellm.calls if p == "/health/test_connection")
    assert probe["litellm_params"]["model"] == "groq/llama-3.1-8b-instant"  # the cheapest catalog model
    assert probe["litellm_params"]["max_tokens"] == 16 and probe["mode"] == "chat"
    # OpenCode refuses a request without a conversation; the id is the check's own and not stored
    assert uuid.UUID(probe["litellm_params"]["litellm_session_id"]).version is not None
    await logins.connect_api_key(stored, "ben", "g-platform", "groq", {"api_key": "gsk-2"}, 20, None)
    sessions = {b["litellm_params"]["litellm_session_id"] for p, b in fake_litellm.calls if p.endswith("connection")}
    assert len(sessions) == 2
    body = fake_litellm.deployments[a.deployment_id]
    assert body["model_name"] == "groq/*" and body["litellm_params"] == {"model": "groq/*", "api_key": "gsk-1"}
    _, secret = await _cred(stored, a.id)
    assert secret == {"api_key": "gsk-1"}


async def test_rejected_key_gets_the_existing_message(stored, fake_litellm, catalog):
    fake_litellm.health = {"status": "error", "result": {"error": "litellm.AuthenticationError: GroqException 401"}}
    with pytest.raises(KeyConnectError, match="doesn't look like a key for this provider") as e:
        await logins.connect_api_key(stored, "ben", "g-platform", "groq", {"api_key": "gsk-bad"}, 20, None)
    assert e.value.status == 400 and "gsk-bad" not in str(e.value)
    assert not fake_litellm.deployments


def _priced(fake_litellm, answers, rows):
    """Catalog `rows` ({model: (mode, price)}); the check of model `m` answers `answers[m]` (an error; none: works)."""
    install = {
        f"groq/{m}": {"litellm_provider": "groq", "mode": mode, "input_cost_per_token": p}
        for m, (mode, p) in rows.items()
    }
    served.install(install)
    tried = []

    def health(body):
        m = body["litellm_params"]["model"].split("/", 1)[1]
        tried.append(m)
        err = answers.get(m, answers.get("*"))
        return {"status": "error", "result": {"error": err}} if err else {"status": "success"}

    fake_litellm.health = health
    return tried


GONE = "litellm.BadRequestError: GroqException - Model m isn't included in your plan"
ROWS = {
    "embed": ("embedding", 1e-9),
    "a": ("chat", 1e-8),
    "b": ("chat", 2e-8),
    "c": ("chat", 3e-8),
    "d": ("chat", 4e-8),
    "e": ("responses", 5e-8),
    "f": ("chat", 6e-8),
    "g": ("chat", 7e-8),
}


@pytest.mark.parametrize(
    ("answers", "tried", "connects"),
    [
        ({}, ["a"], True),  # never an embedding model
        ({"a": GONE}, ["a", "c"], True),  # a model the plan lacks says nothing about the key
        ({"*": GONE}, ["a", "c", "e", "g"], False),
        ({"*": "litellm.AuthenticationError: GroqException 401"}, ["a"], False),
        ({"*": "litellm.RateLimitError: 429"}, ["a"], True),
        # refused once: busy answers after it don't make the key good
        ({"a": "litellm.APIError: 403", "*": "litellm.RateLimitError: 429"}, ["a", "c", "e", "g"], False),
    ],
)
async def test_the_check_tries_other_chat_models(stored, fake_litellm, catalog, answers, tried, connects):
    got = _priced(fake_litellm, answers, ROWS)
    connect = logins.connect_api_key(stored, "ben", "g-platform", "groq", {"api_key": "gsk-1"}, 20, None)
    if connects:
        await connect
    else:
        with pytest.raises(KeyConnectError, match="doesn't look like a key"):
            await connect
    assert got == tried


def test_without_a_chat_model_the_key_is_still_checked(catalog):
    served.install({"groq/embed": {"litellm_provider": "groq", "mode": "embedding", "input_cost_per_token": 1e-9}})
    assert keycheck.probe_models(GEN["groq"], ["groq/embed"]) == ["groq/embed"]


async def test_busy_provider_does_not_block_the_connect(stored, fake_litellm, catalog):
    fake_litellm.health = {"status": "error", "result": {"error": "litellm.RateLimitError: 429"}}
    a = await logins.connect_api_key(stored, "ben", "g-platform", "groq", {"api_key": "gsk-2"}, 20, None)
    assert a.deployment_id in fake_litellm.deployments


async def test_hand_written_api_key_is_checked_too(deps, fake_litellm):
    served_saved = dict(served._map)
    served.install({"deepseek/deepseek-chat": {"litellm_provider": "deepseek", "mode": "chat"}})
    try:
        fake_litellm.health = {"status": "error", "result": {"error": "AuthenticationError 401"}}
        with pytest.raises(KeyConnectError, match="doesn't look like a key"):
            await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-x"}, 20, None)
    finally:
        served.install(served_saved)


async def test_connect_multi_field_provider(stored, fake_litellm):
    vals = {"aws_access_key_id": "AKIA1", "aws_secret_access_key": "s3cr3t", "aws_region_name": "eu-west-1"}
    a = await logins.connect_api_key(stored, "ben", "g-platform", "bedrock", vals, 50, None)
    params = fake_litellm.deployments[a.deployment_id]["litellm_params"]
    assert params == {"model": "bedrock/*", **vals}  # no api_key, nothing from the gateway's environment
    _, secret = await _cred(stored, a.id)
    assert secret == {"api_key": "", "params": vals}
    with pytest.raises(KeyConnectError, match="can't be connected"):
        await logins.connect_api_key(stored, "priya", "g-platform", "bedrock", vals, 50, None)


async def test_multi_field_needs_a_secret_and_known_fields(stored):
    with pytest.raises(KeyConnectError, match="Enter AWS Access Key ID"):
        await logins.connect_api_key(stored, "ben", "g-platform", "bedrock", {"aws_region_name": "eu"}, 50, None)
    with pytest.raises(KeyConnectError, match="has no field"):
        await logins.connect_api_key(
            stored, "ben", "g-platform", "groq", {"api_key": "k", "aws_role_name": "x"}, 1, None
        )
    with pytest.raises(KeyConnectError, match="JSON"):
        vals = {"vertex_project": "p", "vertex_location": "us", "vertex_credentials": "not json"}
        await logins.connect_api_key(stored, "ben", "g-platform", "vertex_ai", vals, 50, None)


async def test_rejected_multi_field_details(stored, fake_litellm):
    fake_litellm.health = {"status": "error", "result": {"error": "AccessDeniedException 403"}}
    vals = {"model": "my-endpoint", "aws_access_key_id": "AKIA2", "aws_secret_access_key": "x"}
    with pytest.raises(KeyConnectError, match="These details were not accepted by"):
        await logins.connect_api_key(stored, "ben", "g-platform", "sagemaker_chat", vals, 50, None)
    probe = next(b for p, b in fake_litellm.calls if p == "/health/test_connection")
    assert probe["litellm_params"]["model"] == "sagemaker_chat/my-endpoint"


async def test_sagemaker_account_serves_its_endpoint(stored, fake_litellm):
    vals = {"model": "my-endpoint", "aws_access_key_id": "AKIA3", "aws_secret_access_key": "x"}
    a = await logins.connect_api_key(stored, "ben", "g-platform", "sagemaker_chat", vals, 50, None)
    assert a.models == ["sagemaker_chat/my-endpoint"]
    assert "model" not in {k for k in fake_litellm.deployments[a.deployment_id]["litellm_params"] if k != "model"}
    _, secret = await _cred(stored, a.id)
    assert secret["endpoint"] == "my-endpoint"


async def test_user_base_url_policy(stored, fake_litellm):
    """https + public only; private / http only when allowlisted; the deployment is marked for the request check."""
    import httpx

    stored.base_transport = httpx.MockTransport(lambda _: httpx.Response(200))
    with pytest.raises(KeyConnectError, match="API Base can't be used"):
        await logins.connect_api_key(
            stored, "ben", "g-platform", "ollama", {"api_base": "http://10.0.0.5:11434"}, 5, None
        )
    with pytest.raises(KeyConnectError, match="can't be used"):
        await logins.connect_api_key(
            stored, "ben", "g-platform", "ollama", {"api_base": "http://redis-kc:6379"}, 5, None
        )
    with pytest.raises(KeyConnectError, match="private"):
        await logins.connect_api_key(
            stored, "ben", "g-platform", "ollama", {"api_base": "https://lan.example.com"}, 5, None
        )
    ok = await logins.connect_api_key(
        stored, "ben", "g-platform", "ollama", {"api_base": "https://ollama.example.com"}, 5, None
    )
    assert ok.deployment_id in fake_litellm.deployments
    stored.base_hosts = lambda: ["10.0.0.0/24"]
    a = await logins.connect_api_key(
        stored, "ben", "g-platform", "ollama", {"api_base": "http://10.0.0.5:11434"}, 5, None
    )
    body = fake_litellm.deployments[a.deployment_id]
    assert body["litellm_params"]["api_base"] == "http://10.0.0.5:11434" and body["model_info"]["kc_user_urls"] == [
        "api_base"
    ]


async def test_providers_route_lists_generated_with_the_sheet_fields(stored, catalog):
    import httpx
    from keyconnect_api.accounts import service
    from keyconnect_api.app import create_app
    from keyconnect_api.auth import Principal, app_principal

    service.set_deps(stored)
    app = create_app()
    app.dependency_overrides[app_principal] = lambda: Principal("ben", "g-platform", "one", False, "app")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
            got = (await c.get("/api/app/providers")).json()
            by_id = {p["id"]: p for p in got}
            assert len(got) == 128
            groq = by_id["groq"]
            assert groq["generated"] is True and groq["straightforward"] is True and groq["model_count"] == 2
            assert groq["key_hint"] == "Your GROQ_API_KEY" and groq["needs_base_url"] is False
            assert [f["name"] for f in groq["fields"]] == ["api_key"]
            assert by_id["claude"]["generated"] is False and by_id["claude"]["fields"] == []
            assert by_id["ollama"]["needs_base_url"] is True and by_id["bedrock"]["straightforward"] is False
            r = await c.post(
                "/api/app/accounts",
                json={"provider_id": "groq", "fields": {"api_key": "gsk-r"}, "weekly_budget_usd": 10},
            )
            assert r.status_code == 201, r.text
            assert "gsk-r" not in r.text
    finally:
        service.set_deps(None)


async def test_no_catalog_model_lists_the_entered_endpoints_models(stored, fake_litellm):
    """An OpenAI-compatible endpoint the user entered: `<api_base>/models` (base-URL policy, no redirects)."""
    import httpx

    seen = []

    def models(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(200, json={"data": [{"id": "qwen3-32b"}, {"id": "llama-3.3-70b"}]})

    stored.base_transport = httpx.MockTransport(models)
    stored.base_hosts = lambda: ["10.0.0.0/24"]
    vals = {"api_base": "http://10.0.0.7:8000/v1", "api_key": "local-key"}
    a = await logins.connect_api_key(stored, "ben", "g-platform", "hosted_vllm", vals, 5, None)
    assert a.models == ["hosted_vllm/llama-3.3-70b", "hosted_vllm/qwen3-32b"]
    assert seen == [("http://10.0.0.7:8000/v1/models", "Bearer local-key")]
    probe = next(b for p, b in fake_litellm.calls if p == "/health/test_connection")  # checked on a listed model
    assert probe["litellm_params"]["model"] == "hosted_vllm/llama-3.3-70b"
    assert probe["litellm_params"]["api_base"] == "http://10.0.0.7:8000/v1"


@pytest.mark.parametrize(
    "answer",
    [(404, "text/plain", b"not found"), (200, "text/html", b"<html>Welcome</html>"), (200, "text/plain", b'{"ok": 1}')],
)
async def test_entered_address_that_is_no_model_api_is_refused(stored, fake_litellm, answer):
    import httpx

    status, kind, body = answer
    stored.base_transport = httpx.MockTransport(
        lambda _: httpx.Response(status, content=body, headers={"content-type": kind})
    )
    stored.base_hosts = lambda: ["10.0.0.0/24"]
    vals = {"api_base": "http://10.0.0.7:8000/nothing", "api_key": "local-key"}
    with pytest.raises(KeyConnectError, match="No model list at this address") as e:
        await logins.connect_api_key(stored, "ben", "g-platform", "hosted_vllm", vals, 5, None)
    assert e.value.status == 400 and not fake_litellm.deployments


async def test_entered_address_refusing_the_key(stored, fake_litellm):
    import httpx

    stored.base_transport = httpx.MockTransport(lambda _: httpx.Response(401, json={"error": "bad key"}))
    stored.base_hosts = lambda: ["10.0.0.0/24"]
    vals = {"api_base": "http://10.0.0.7:8000/v1", "api_key": "wrong"}
    with pytest.raises(KeyConnectError, match="These details were not accepted by"):
        await logins.connect_api_key(stored, "ben", "g-platform", "hosted_vllm", vals, 5, None)
    assert not fake_litellm.deployments


@pytest.fixture
async def own(stored):
    """`hosted_vllm` asks for a price, `groq` has a catalog; both reach a server in the allowed network."""
    async with stored.sessions() as s, s.begin():
        await definitions.sync_generated(s, generated.generate(SNAP, MD, HAND, {"groq", "moonshot"}))
    stored.base_hosts = lambda: ["10.0.0.0/24"]
    return stored


OWN = {"api_base": "http://10.0.0.7:8000/v1", "input_price_per_1m": "0.5", "output_price_per_1m": "0"}


async def test_entered_price_reaches_the_deployment(own, fake_litellm):
    import httpx

    own.base_transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"data": [{"id": "qwen3"}]}))
    a = await logins.connect_api_key(own, "ben", "g-platform", "hosted_vllm", OWN, 5, None)
    params = fake_litellm.deployments[a.deployment_id]["litellm_params"]
    assert params["input_cost_per_token"] == 0.5e-6 and params["output_cost_per_token"] == 0
    assert "input_price_per_1m" not in params
    probe = next(b for p, b in fake_litellm.calls if p == "/health/test_connection")["litellm_params"]
    assert not {"input_cost_per_token", "input_price_per_1m"} & set(probe)  # LiteLLM would keep it for every account
    _, secret = await _cred(own, a.id)
    assert secret["params"] == OWN  # a rebuilt deployment gets it again, the export writes it


@pytest.mark.parametrize("price", ["", "free", "-1", "nan", "0,5", "1e3"])
async def test_price_must_be_a_number(own, price):
    with pytest.raises(KeyConnectError, match="Input price, \\$ per 1M tokens"):
        vals = {**OWN, "input_price_per_1m": price}
        await logins.connect_api_key(own, "ben", "g-platform", "hosted_vllm", vals, 5, None)


def _raises(error):
    def handler(request):
        raise error("no", request=request)

    return handler


@pytest.mark.parametrize("provider", ["hosted_vllm", "moonshot"])  # lists its models itself | models from the catalog
@pytest.mark.parametrize("error", ["ConnectError", "ConnectTimeout"])
async def test_dead_address_is_refused(own, fake_litellm, catalog, provider, error):
    import httpx

    served._map["moonshot/kimi-k2"] = {"litellm_provider": "moonshot", "mode": "chat", "input_cost_per_token": 6e-7}
    own.base_transport = httpx.MockTransport(_raises(getattr(httpx, error)))
    fake_litellm.health = {"status": "error", "result": {"error": "InternalServerError: OpenAIException - Connection"}}
    vals = OWN if provider == "hosted_vllm" else {"api_key": "sk-1", "api_base": OWN["api_base"]}
    with pytest.raises(KeyConnectError, match="Nobody answers at this address") as e:
        await logins.connect_api_key(own, "ben", "g-platform", provider, vals, 5, None)
    assert e.value.status == 400 and not fake_litellm.deployments


async def test_slow_address_still_connects(own, fake_litellm):
    import httpx

    own.base_transport = httpx.MockTransport(_raises(httpx.ReadTimeout))
    a = await logins.connect_api_key(own, "ben", "g-platform", "hosted_vllm", OWN, 5, None)
    assert a.deployment_id in fake_litellm.deployments


@pytest.mark.parametrize("answer", [(503, {}), (200, {"object": "list", "data": None})])
async def test_busy_or_empty_endpoint_still_connects(stored, fake_litellm, answer):
    import httpx

    stored.base_transport = httpx.MockTransport(lambda _: httpx.Response(answer[0], json=answer[1]))
    stored.base_hosts = lambda: ["10.0.0.0/24"]
    vals = {"api_base": "http://10.0.0.7:8000/v1", "api_key": "local-key"}
    a = await logins.connect_api_key(stored, "ben", "g-platform", "hosted_vllm", vals, 5, None)
    assert a.models == [] and a.deployment_id in fake_litellm.deployments


async def test_litellm_down_says_try_again(stored, fake_litellm, catalog, monkeypatch):
    import httpx

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(stored.litellm, "_http", httpx.AsyncClient(transport=httpx.MockTransport(down)))
    with pytest.raises(KeyConnectError, match="Try again") as e:
        await logins.connect_api_key(stored, "ben", "g-platform", "groq", {"api_key": "gsk-9"}, 20, None)
    assert e.value.status == 503


async def test_base_hosts_only_the_server_with_the_file_writes(tmp_path):
    import fakeredis
    from keyconnect_plugin.ledger import keys

    r = fakeredis.FakeAsyncRedis(decode_responses=True)
    f = tmp_path / "config.yaml"
    f.write_text("connect:\n  allowedBaseHosts: [fake-provider]\n")
    await connect_form.mirror_base_hosts(r, f)
    await connect_form.mirror_base_hosts(r, tmp_path / "none.yaml")  # a second server without the config folder
    assert await r.get(keys.cfg_base_hosts()) == '["fake-provider"]'
    f.write_text("connect: {}\n")  # the setting removed where the file is
    await connect_form.mirror_base_hosts(r, f)
    assert await r.get(keys.cfg_base_hosts()) == "[]"
