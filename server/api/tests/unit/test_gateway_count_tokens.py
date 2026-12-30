"""WP-gateway L1: `POST /v1/messages/count_tokens` (gateway-runtime "Main-host /v1 allowlist": Token counting,
Token counting never uses another group's account).

Fake LiteLLM `/key/info` and fakeredis (as in `test_gateway_models`); `credentials.credential_for` and the
provider are faked (httpx MockTransport)."""

import json
import uuid

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient
from keyconnect_api import keyauth
from keyconnect_api.accounts import credentials
from keyconnect_api.accounts.credentials import Credential
from keyconnect_api.app import create_app
from keyconnect_api.litellm_admin.client import LiteLLM, key_hash
from keyconnect_api.routes import count_tokens as ct

GOOD, LONER = "sk-kc-good", "sk-kc-loner"

OWN, NOCRED, OTHER = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
OAT = "sk-ant-oat01-secret"
BODY = {"model": "claude-sonnet-4-5", "messages": [{"role": "user", "content": "hi"}]}


class Provider:
    def __init__(self):
        self.calls: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return httpx.Response(200, json={"input_tokens": 42})


class World:
    def __init__(self):
        server = fakeredis.FakeServer()
        self.r = fakeredis.FakeAsyncRedis(server=server, decode_responses=True)
        self.sync = fakeredis.FakeRedis(server=server, decode_responses=True)
        self.keys = {
            key_hash(GOOD): {"metadata": {"kc_user": "ben"}},
            key_hash(LONER): {"metadata": {"kc_user": "lone"}},
        }
        self.sync.hset("kc:user:ben", mapping={"group_id": "g1", "group_state": "one", "enabled": "1"})
        self.sync.hset("kc:user:lone", mapping={"group_id": "", "group_state": "none", "enabled": "1"})

    def handler(self, request: httpx.Request) -> httpx.Response:
        info = self.keys.get(request.url.params["key"])
        return httpx.Response(200, json={"info": info}) if info else httpx.Response(404, json={"error": "nope"})


def auth(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


@pytest.fixture
def world(monkeypatch):
    w = World()
    r = w.sync

    def acct(aid, owner, group, models, **h):
        r.hset(
            f"kc:acct:{aid}",
            mapping={"owner": owner, "group": group, "status": "active", "deployment_id": f"d-{aid}", **h},
        )
        r.sadd(f"kc:acct:{aid}:models", *models)
        r.sadd(f"kc:group:{group}:accounts", aid)

    acct(OWN, "ben", "g1", ["anthropic/claude-sonnet-4-5"])
    acct(OTHER, "zed", "g2", ["anthropic/claude-opus-4-1"], sharing="1")
    w.acct = acct
    keyauth.configure(LiteLLM("http://litellm", "mk", httpx.AsyncClient(transport=httpx.MockTransport(w.handler))), w.r)
    keyauth.clear_cache()
    w.creds = {OWN: Credential("https://claude.test", {"x-extra": "1"}, OAT), OTHER: Credential(None, {}, "sk-ant-api")}
    w.asked: list[uuid.UUID] = []

    async def fake_credential_for(account_id, deps=None):
        w.asked.append(account_id)
        return w.creds.get(str(account_id))

    monkeypatch.setattr(credentials, "credential_for", fake_credential_for)
    w.provider = Provider()
    monkeypatch.setattr(ct, "transport", httpx.MockTransport(w.provider.handler))
    w.dns = {"claude.test": ["93.184.215.14"], "api.anthropic.com": ["160.79.104.10"]}

    async def resolve(host):
        return w.dns.get(host, [])

    monkeypatch.setattr(ct, "resolver", resolve)
    yield w
    keyauth.configure(None, None)
    keyauth.clear_cache()


@pytest.fixture
def client(world):
    return TestClient(create_app())


def post(client, body=BODY, key=GOOD, **headers):
    return client.post(
        "/v1/messages/count_tokens", json=body, headers={**auth(key), "anthropic-version": "2023-06-01", **headers}
    )


def reservations(w) -> list[str]:
    """Every redis-kc key: count_tokens writes nothing (no reservation, pin or active-set entry); the API-key
    rate-limit counters (`kc:api:rate:*`, security review 14.2 M5) are the only writes."""
    return sorted(k for k in w.sync.keys("*") if not k.startswith("kc:api:rate:"))


def test_forwards_to_own_group_account_with_the_provider_count(client, world):
    before = reservations(world)
    r = post(client, **{"anthropic-beta": "token-counting-2024-11-01"})
    assert r.status_code == 200, r.text
    assert r.json() == {"input_tokens": 42}
    (req,) = world.provider.calls
    # through the outbound guard: connected to the vetted address, Host and SNI keep the name
    assert str(req.url) == "https://93.184.215.14/v1/messages/count_tokens"
    assert req.headers["host"] == "claude.test" and req.extensions["sni_hostname"] == "claude.test"
    assert req.headers["authorization"] == f"Bearer {OAT}"
    assert "x-api-key" not in req.headers
    assert set(req.headers["anthropic-beta"].split(",")) == {"token-counting-2024-11-01", "oauth-2025-04-20"}
    assert req.headers["anthropic-version"] == "2023-06-01"
    assert req.headers["x-extra"] == "1"
    sent = json.loads(req.content)
    assert sent == {**BODY, "model": "claude-sonnet-4-5"}
    assert world.asked == [uuid.UUID(OWN)]
    assert reservations(world) == before  # no window reservation


def test_prefixed_model_and_api_key_account(client, world):
    world.creds[OWN] = Credential(None, {}, "sk-ant-api03-x")
    r = post(client, {**BODY, "model": "anthropic/claude-sonnet-4-5"})
    assert r.status_code == 200
    (req,) = world.provider.calls
    assert str(req.url) == "https://160.79.104.10/v1/messages/count_tokens"
    assert req.headers["host"] == "api.anthropic.com"
    assert req.headers["x-api-key"] == "sk-ant-api03-x"
    assert "authorization" not in req.headers
    assert json.loads(req.content)["model"] == "claude-sonnet-4-5"


def test_never_uses_another_groups_account(client, world):
    r = post(client, {**BODY, "model": "claude-opus-4-1"})
    assert r.status_code == 404
    assert r.json()["error"]["type"] == "keyconnect_model_not_available"
    assert world.provider.calls == [] and world.asked == []


def test_non_anthropic_model_not_available(client, world):
    world.acct(str(uuid.uuid4()), "ben", "g1", ["openai/gpt-4.1"])
    r = post(client, {**BODY, "model": "openai/gpt-4.1"})
    assert r.status_code == 404
    assert r.json()["error"]["type"] == "keyconnect_model_not_available"
    assert world.provider.calls == []


def test_account_without_credential_is_skipped(client, world):
    world.acct(NOCRED, "ben", "g1", ["anthropic/claude-sonnet-4-5"])
    world.sync.rpush("kc:queue:ben", f"own:{NOCRED}", f"own:{OWN}")
    r = post(client)
    assert r.status_code == 200
    assert world.asked == [uuid.UUID(NOCRED), uuid.UUID(OWN)]
    assert len(world.provider.calls) == 1


def test_no_usable_credential_is_unavailable(client, world):
    world.creds.clear()
    r = post(client)
    assert r.status_code == 503
    assert r.json()["error"]["type"] == "keyconnect_unavailable"
    assert world.provider.calls == []


def test_provider_error_passes_through(client, world, monkeypatch):
    err = {"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}
    monkeypatch.setattr(ct, "transport", httpx.MockTransport(lambda _: httpx.Response(400, json=err)))
    r = post(client)
    assert r.status_code == 400 and r.json() == err


def test_missing_model_is_bad_request(client, world):
    r = post(client, {"messages": []})
    assert r.status_code == 400
    assert r.json()["error"]["type"] == "keyconnect_bad_request"


def test_group_required_and_key_required(client, world):
    assert post(client, key=LONER).status_code == 403
    r = client.post("/v1/messages/count_tokens", json=BODY, headers={"anthropic-version": "2023-06-01"})
    assert r.status_code == 401
    assert r.json()["type"] == "error"


@pytest.mark.parametrize(
    ("base", "dns"),
    [
        ("http://claude.test", ["93.184.215.14"]),  # not https
        ("https://claude.test", ["10.0.0.5"]),  # private address
        ("https://claude.test", ["169.254.169.254"]),  # cloud metadata
        ("https://claude.test", ["93.184.215.14", "127.0.0.1"]),  # any non-public address
    ],
)
def test_api_base_goes_through_the_outbound_guard(client, world, base, dns):
    # security review 14.2 follow-up to M4: count_tokens forwards with outbound.fetch (https, public address only)
    world.creds[OWN] = Credential(base, {}, OAT)
    world.dns["claude.test"] = dns
    r = post(client)
    assert r.status_code == 503 and r.json()["error"]["type"] == "keyconnect_unavailable", r.text
    assert world.provider.calls == []


def test_provider_redirect_is_not_followed(client, world, monkeypatch):
    calls = []

    def redirect(request):
        calls.append(request)
        return httpx.Response(302, headers={"location": "http://10.0.0.5/"})

    monkeypatch.setattr(ct, "transport", httpx.MockTransport(redirect))
    r = post(client)
    assert r.status_code == 503 and len(calls) == 1


def test_tokens_are_counted_for_the_conversation_of_the_request(client, world, monkeypatch):
    """Claude Code names its session in a header: the count looks at the account the conversation is pinned to."""
    seen = []
    real = ct.state.load

    async def load(r, caller, model, deployments, kh, conv, now):
        seen.append(conv)
        return await real(r, caller, model, deployments, kh, conv, now)

    monkeypatch.setattr(ct.state, "load", load)
    session = {"x-claude-code-session-id": "5f0c1b9e-0000-4000-8000-000000000001"}
    post(client, **session)
    assert seen[0] == "74eaa5e6eb33380283e728b045d9a1e9"  # the pin of test_conversation_id.py
