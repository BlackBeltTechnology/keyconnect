"""WP-gateway L1: API-key callers (`keyauth`) and the per-user model list (`GET /v1/models*`).

Fake LiteLLM `/key/info` (httpx MockTransport) and fakeredis holding the membership and account mirror."""

import json

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient
from keyconnect_api import keyauth
from keyconnect_api.app import create_app
from keyconnect_api.litellm_admin.client import LiteLLM, key_hash

GOOD, NOUSER, LONER = "sk-kc-good", "sk-kc-nouser", "sk-kc-loner"


class World:
    def __init__(self):
        self.keys = {
            key_hash(GOOD): {"metadata": {"kc_user": "ben"}},
            key_hash(NOUSER): {"metadata": {}},
            key_hash(LONER): {"metadata": {"kc_user": "lone"}},
        }
        self.info_calls = 0
        server = fakeredis.FakeServer()
        self.r = fakeredis.FakeAsyncRedis(server=server, decode_responses=True)
        self.sync = fakeredis.FakeRedis(server=server, decode_responses=True)
        self.now = 1000.0

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/key/info"
        self.info_calls += 1
        info = self.keys.get(request.url.params["key"])
        return httpx.Response(200, json={"info": info}) if info else httpx.Response(404, json={"error": "nope"})

    def seed(self):
        r = self.sync
        r.hset("kc:user:ben", mapping={"group_id": "g1", "group_state": "one", "enabled": "1"})
        r.hset("kc:user:ann", mapping={"group_id": "g1", "group_state": "one", "enabled": "1"})
        r.hset("kc:user:lone", mapping={"group_id": "", "group_state": "none", "enabled": "1"})

        def acct(aid, owner, group, models, **h):
            r.hset(f"kc:acct:{aid}", mapping={"owner": owner, "group": group, "status": "active", **h})
            r.sadd(f"kc:acct:{aid}:models", *models)
            r.sadd(f"kc:group:{group}:accounts", aid)

        acct("own", "ben", "g1", ["anthropic/claude-sonnet-4-5"])
        acct("shared", "ann", "g1", ["openai/gpt-4.1"], sharing="1")
        acct("private", "ann", "g1", ["openai/o3"], sharing="0")
        acct("gifted", "ann", "g1", ["github_copilot/gpt-4.1"], sharing="0")
        r.sadd("kc:acct:gifted:gifts", "gift1")
        r.hset("kc:gift:gift1", mapping={"receiver": "ben", "status": "active", "ends_ms": "0"})
        acct("gone", "ben", "g1", ["openai/gpt-5"], status="removed")
        acct("other", "zed", "g2", ["moonshot/kimi-k2"], sharing="1")


@pytest.fixture
def world():
    w = World()
    w.seed()
    keyauth.configure(LiteLLM("http://litellm", "mk", httpx.AsyncClient(transport=httpx.MockTransport(w.handler))), w.r)
    keyauth.set_clock(lambda: w.now)
    keyauth.clear_cache()
    yield w
    keyauth.configure(None, None)
    keyauth.set_clock(None)
    keyauth.clear_cache()


@pytest.fixture
def client(world):
    return TestClient(create_app())


def auth(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


def ids(response) -> list[str]:
    return [m["id"] for m in response.json()["data"]]


def test_no_key_is_401(client):
    r = client.get("/v1/models")
    assert r.status_code == 401
    assert r.json()["error"]["type"] == "keyconnect_unauthenticated"


def test_unknown_key_and_key_without_owner_are_401(client):
    assert client.get("/v1/models", headers=auth("sk-kc-nope")).status_code == 401
    assert client.get("/v1/models", headers=auth(NOUSER)).status_code == 401


@pytest.mark.parametrize(
    "extra",
    [
        {"status": "deleted", "deleted_at": "2026-01-01T00:00:00Z"},
        {"blocked": True},
        {"expires": "2000-01-01T00:00:00Z"},
    ],
)
def test_deleted_blocked_or_expired_key_is_401(client, world, extra):
    """LiteLLM 1.109.1 still answers `/key/info` for a deleted key, marked `status: deleted`."""
    world.keys[key_hash(GOOD)].update(extra)
    assert client.get("/v1/models", headers=auth(GOOD)).status_code == 401


def test_caller_without_exactly_one_group_is_403(client):
    r = client.get("/v1/models", headers=auth(LONER))
    assert r.status_code == 403
    assert r.json()["error"]["type"] == "keyconnect_group_required"


def test_model_list_follows_the_callers_accounts(client):
    """#gateway-runtime "Model list follows the caller's accounts": own, shared and gifted accounts only."""
    r = client.get("/v1/models", headers=auth(GOOD))
    assert r.status_code == 200
    assert ids(r) == ["anthropic/claude-sonnet-4-5", "github_copilot/gpt-4.1", "openai/gpt-4.1"]
    m = r.json()["data"][0]
    assert {"context_window", "max_output_tokens", "input_cost_per_mtok", "output_cost_per_mtok", "reasoning"} <= set(m)
    assert m["owned_by"] == "anthropic" and m["input_types"]


def test_x_api_key_header_is_accepted(client):
    assert client.get("/v1/models", headers={"x-api-key": GOOD}).status_code == 200


def test_anthropic_client_gets_anthropic_list_shape(client):
    r = client.get("/v1/models", headers={**auth(GOOD), "anthropic-version": "2023-06-01"})
    body = r.json()
    assert r.status_code == 200
    assert body["has_more"] is False and body["first_id"] == "anthropic/claude-sonnet-4-5"
    assert body["data"][0]["type"] == "model" and "display_name" in body["data"][0]


def test_key_info_cached_15s_then_rechecked(client, world):
    """#E161: a key deleted in LiteLLM without a bust still works until the 15 s cache bound, then 401."""
    assert client.get("/v1/models", headers=auth(GOOD)).status_code == 200
    del world.keys[key_hash(GOOD)]
    world.now += 14
    assert client.get("/v1/models", headers=auth(GOOD)).status_code == 200
    assert world.info_calls == 1
    world.now += 2
    assert client.get("/v1/models", headers=auth(GOOD)).status_code == 401


@pytest.mark.parametrize("payload", [{"key_hash": key_hash(GOOD)}, {"user_id": "ben"}])
def test_pubsub_bust_drops_the_cache_entry(client, world, payload):
    """#gateway-runtime "Revoked key on another replica": the bust message drops the entry at once."""
    assert client.get("/v1/models", headers=auth(GOOD)).status_code == 200
    del world.keys[key_hash(GOOD)]
    keyauth.on_bust(json.dumps(payload))
    assert client.get("/v1/models", headers=auth(GOOD)).status_code == 401


def test_get_model_with_slash_and_bare_ids(client):
    r = client.get("/v1/models/anthropic/claude-sonnet-4-5", headers=auth(GOOD))
    assert r.status_code == 200 and r.json()["id"] == "anthropic/claude-sonnet-4-5"
    r = client.get("/v1/models/claude-sonnet-4-5", headers=auth(GOOD))
    assert r.status_code == 200 and r.json()["id"] == "anthropic/claude-sonnet-4-5"


def test_ambiguous_bare_id_is_404_naming_candidates(client):
    r = client.get("/v1/models/gpt-4.1", headers=auth(GOOD))
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["type"] == "keyconnect_model_ambiguous"
    assert "openai/gpt-4.1" in err["message"] and "github_copilot/gpt-4.1" in err["message"]


def test_unreachable_model_is_404(client):
    for mid in ("openai/o3", "moonshot/kimi-k2", "openai/gpt-5"):
        r = client.get(f"/v1/models/{mid}", headers=auth(GOOD))
        assert r.status_code == 404
        assert r.json()["error"]["type"] == "keyconnect_model_not_available"


def test_provider_shared_with_all_groups_is_listed_within_the_groups_cap(client, world):
    """D18: a shared provider has no group of its own; a group with a cap above 0 may call it, so it lists it."""
    r = world.sync
    for aid, model, cap, status in (
        ("all", "custom_openai/fake-chat", "100", "active"),
        ("zero", "deepseek/deepseek-chat", "0", "active"),
        ("dead", "openrouter/x", "100", "removed"),
    ):
        head = {"owner": "", "group": "", "shared_all": "1", "status": status}
        r.hset(f"kc:acct:{aid}", mapping=head)
        r.sadd(f"kc:acct:{aid}:models", model)
        r.hset(f"kc:acct:{aid}:caps", "g1", cap)
        r.sadd("kc:group:g1:accounts", aid)
    listed = ids(client.get("/v1/models", headers=auth(GOOD)))
    assert "custom_openai/fake-chat" in listed
    assert "deepseek/deepseek-chat" not in listed and "openrouter/x" not in listed
    assert client.get("/v1/models/custom_openai/fake-chat", headers=auth(GOOD)).status_code == 200


@pytest.fixture
def families_file(tmp_path, monkeypatch):
    f = tmp_path / "families.json"
    monkeypatch.setenv("KEYCONNECT_CHAT_FAMILIES_FILE", str(f))
    return f


def by_id(r) -> dict:
    return {m["id"]: m for m in r.json()["data"]}


def test_recommended_api_follows_the_families_file(client, families_file):
    """#protocol-conformance: a listed family's models recommend chat completions, others (and an empty file)
    responses; the family key is set for every model of a conformance family."""
    families_file.write_text('["Claude"]')
    models = by_id(client.get("/v1/models", headers=auth(GOOD)))
    assert models["anthropic/claude-sonnet-4-5"]["recommended_api"] == "chat_completions"
    assert models["anthropic/claude-sonnet-4-5"]["family"] == "claude"
    assert models["openai/gpt-4.1"]["recommended_api"] == "responses" and models["openai/gpt-4.1"]["family"] == "openai"
    assert models["github_copilot/gpt-4.1"]["recommended_api"] == "responses"
    assert models["github_copilot/gpt-4.1"]["family"] is None
    families_file.write_text("[]")
    models = by_id(client.get("/v1/models", headers=auth(GOOD)))
    assert {m["recommended_api"] for m in models.values()} == {"responses"}


def test_unreadable_families_file_gives_responses_with_a_warning(client, families_file, caplog):
    families_file.write_text("{not json")
    with caplog.at_level("WARNING"):
        r = client.get("/v1/models", headers=auth(GOOD))
    assert {m["recommended_api"] for m in r.json()["data"]} == {"responses"}
    assert "unreadable" in caplog.text


def test_recommended_api_family_and_cache_prices_in_every_shape(client, families_file):
    families_file.write_text('["Claude"]')
    fields = {"recommended_api", "family", "cache_read_cost_per_mtok", "cache_write_cost_per_mtok"}
    anthropic = client.get("/v1/models", headers={**auth(GOOD), "anthropic-version": "2023-06-01"})
    assert fields <= set(anthropic.json()["data"][0])
    assert anthropic.json()["data"][0]["recommended_api"] == "chat_completions"
    one = client.get("/v1/models/anthropic/claude-sonnet-4-5", headers=auth(GOOD)).json()
    assert fields <= set(one) and one["recommended_api"] == "chat_completions"
    one = client.get("/v1/models/anthropic/claude-sonnet-4-5", headers={**auth(GOOD), "anthropic-version": "1"}).json()
    assert fields <= set(one) and one["family"] == "claude"


def test_cache_prices_come_from_the_served_map(client, families_file, monkeypatch):
    from keyconnect_api.catalog import served

    entry = {"cache_read_input_token_cost": 3e-7, "cache_creation_input_token_cost": 3.75e-6}
    monkeypatch.setattr(served, "lookup", lambda mid: entry)
    m = client.get("/v1/models/anthropic/claude-sonnet-4-5", headers=auth(GOOD)).json()
    assert m["cache_read_cost_per_mtok"] == 0.3 and m["cache_write_cost_per_mtok"] == 3.75


def test_families_reader_falls_back_to_the_old_path_with_a_warning(tmp_path, monkeypatch, caplog):
    from keyconnect_api.catalog import conformance_families as cf

    old = tmp_path / "old.json"
    old.write_text('["Kimi"]')
    monkeypatch.setenv("KEYCONNECT_CHAT_FAMILIES_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setattr(cf, "LEGACY_FAMILIES_FILE", old)
    with caplog.at_level("WARNING"):
        assert cf.chat_families() == ["Kimi"]
    assert "KEYCONNECT_CHAT_FAMILIES_FILE" in caplog.text


def test_missing_families_file_warns_once_per_process(tmp_path, monkeypatch, caplog):
    from keyconnect_api.catalog import conformance_families as cf

    monkeypatch.setenv("KEYCONNECT_CHAT_FAMILIES_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setattr(cf, "LEGACY_FAMILIES_FILE", tmp_path / "also-missing.json")
    monkeypatch.setattr(cf, "_warned", set())
    with caplog.at_level("WARNING"):
        assert cf.chat_families() == [] and cf.chat_families() == []
    assert caplog.text.count("not found") == 1
