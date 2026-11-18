"""Security review 14.2 hardening (L1): request-size caps and authentication before the body (M2), rate limits
and the negative key cache on keyconnect-api's API-key routes `/v1/models*` and `/v1/messages/count_tokens` (M5),
scrubbed LiteLLM errors (L1), JWKS refetch limit (L4).

Fake LiteLLM `/key/info` (httpx MockTransport) and fakeredis for the membership mirror and the rate-limit counters."""

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient
from keyconnect_api import keyauth
from keyconnect_api.app import create_app
from keyconnect_api.litellm_admin.client import LiteLLM, key_hash

GOOD, OTHER = "sk-kc-good", "sk-kc-other"
MB = 1024 * 1024


class World:
    def __init__(self):
        self.keys = {
            key_hash(GOOD): {"metadata": {"kc_user": "ben"}},
            key_hash(OTHER): {"metadata": {"kc_user": "ann"}},
        }
        self.info_calls = 0
        server = fakeredis.FakeServer()
        self.r = fakeredis.FakeAsyncRedis(server=server, decode_responses=True)
        sync = fakeredis.FakeRedis(server=server, decode_responses=True)
        for u in ("ben", "ann"):
            sync.hset(f"kc:user:{u}", mapping={"group_id": "g1", "group_state": "one", "enabled": "1"})
        self.now = 1000.0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.info_calls += 1
        info = self.keys.get(request.url.params["key"])
        return httpx.Response(200, json={"info": info}) if info else httpx.Response(404, json={"error": "nope"})


@pytest.fixture
def world(monkeypatch):
    for k, v in {
        "KEYCONNECT_RATELIMIT_KEY_PER_MIN": "3",
        "KEYCONNECT_RATELIMIT_KEY_IP_PER_MIN": "5",
        "KEYCONNECT_RATELIMIT_KEY_FAIL_PER_MIN": "2",
    }.items():
        monkeypatch.setenv(k, v)
    w = World()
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


def bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


# ---- M2: size caps, authentication before the body


def test_declared_body_over_1mb_is_413_before_anything_else(client):
    r = client.post("/api/web/keys", content=b"x", headers={"Content-Length": str(MB + 1)})
    assert r.status_code == 413
    assert r.json()["error"]["type"] == "keyconnect_request_too_large"


def test_streamed_body_over_1mb_is_413(client):
    r = client.post("/api/web/keys", content=iter([b"x" * MB, b"x" * 10]))  # chunked, no Content-Length
    assert r.status_code == 413


def test_count_tokens_cap_is_32mb(client, world):
    r = client.post(
        "/v1/messages/count_tokens", headers=bearer(GOOD) | {"Content-Length": str(32 * MB + 1)}, content=b"x"
    )
    assert r.status_code == 413
    assert world.info_calls == 0  # refused before the key lookup


def test_count_tokens_authenticates_before_parsing_the_body(client):
    r = client.post("/v1/messages/count_tokens", content=b"{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 401  # not 422: the body was never parsed
    assert r.json()["error"]["type"] == "keyconnect_unauthenticated"


def test_anthropic_clients_get_the_anthropic_error_shape(client):
    r = client.post("/v1/messages/count_tokens", content=b"{}", headers={"anthropic-version": "2023-06-01"})
    assert r.status_code == 401 and r.json()["type"] == "error"


# ---- M5: negative cache, per-IP and per-key limits


def test_failed_key_lookup_is_negative_cached_15s(client, world):
    for _ in range(2):
        assert client.get("/v1/models", headers=bearer("sk-kc-unknown")).status_code == 401
    assert world.info_calls == 1
    world.now += 16
    assert client.get("/v1/models", headers=bearer("sk-kc-unknown")).status_code == 401
    assert world.info_calls == 2


def test_failed_lookups_per_ip_are_limited_without_a_lookup(client, world):
    for i in range(2):
        assert client.get("/v1/models", headers=bearer(f"sk-kc-random-{i}")).status_code == 401
    r = client.get("/v1/models", headers=bearer("sk-kc-random-x"))
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert world.info_calls == 2  # the third unknown key never reached LiteLLM


def test_per_key_limit_counts_count_tokens_once(client):
    bad_json = {"Content-Type": "application/json"} | bearer(GOOD)
    assert client.post("/v1/messages/count_tokens", content=b"{x", headers=bad_json).status_code == 422
    assert client.get("/v1/models", headers=bearer(GOOD)).status_code == 200
    assert client.get("/v1/models", headers=bearer(GOOD)).status_code == 200
    r = client.get("/v1/models", headers=bearer(GOOD))
    assert r.status_code == 429 and r.json()["error"]["type"] == "keyconnect_rate_limited"
    assert client.get("/v1/models", headers=bearer(OTHER)).status_code == 200  # per key, not per user group


def test_per_ip_limit_spans_keys(client):
    for secret in (GOOD, GOOD, GOOD, OTHER, OTHER):
        client.get("/v1/models", headers=bearer(secret))
    assert client.get("/v1/models", headers=bearer(OTHER)).status_code == 429


def test_free_text_body_fields_have_length_caps():
    from keyconnect_api.routes.app.accounts import ApiKeyAccount, LoginRedirect, LoginStart
    from pydantic import ValidationError

    for model, field in ((ApiKeyAccount, "api_key"), (LoginRedirect, "redirect_url"), (LoginStart, "provider_id")):
        base = {"provider_id": "p", "api_key": "k", "redirect_url": "http://127.0.0.1/cb"}
        fields = {k: v for k, v in base.items() if k in model.model_fields}
        with pytest.raises(ValidationError):
            model(**(fields | {field: "x" * 10_000}))


async def test_litellm_error_text_is_scrubbed_before_it_is_kept():
    """Security review 14.2 L1: a LiteLLM error echoing the request never carries a provider token into the
    `litellm_write_log.error` column or a log line."""
    from keyconnect_api.litellm_admin.client import LiteLLMError

    echo = (
        '{"detail": {"input": {"api_key": "gho_ABCDEFabcdef0123456789xyz",'
        ' "x": "AIzaSyABCDEFabcdef0123456789abcdef01234"}}}'
    )
    ll = LiteLLM(
        "http://litellm",
        "mk",
        httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(422, text=echo))),
    )
    with pytest.raises(LiteLLMError) as e:
        await ll.call("POST", "/model/new", {"x": 1})
    assert "ABCDEFabcdef0123456789" not in str(e.value) and "422" in str(e.value)


async def test_unknown_kids_refetch_the_jwks_at_most_once_per_30s(monkeypatch):
    """Security review 14.2 L4: tokens with random `kid`s do not turn into one Keycloak `/certs` call each."""
    import jwt as pyjwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from keyconnect_api import settings
    from keyconnect_api.security import oidc as oidc_mod

    calls = []

    def certs(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"keys": []})

    now = [100.0]
    monkeypatch.setattr(oidc_mod.time, "monotonic", lambda: now[0])
    o = oidc_mod.OIDC(
        settings.load({"KEYCONNECT_DOMAIN": "kc.test"}), httpx.AsyncClient(transport=httpx.MockTransport(certs))
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for i in range(5):
        token = pyjwt.encode({"sub": "x"}, key, algorithm="RS256", headers={"kid": f"random-{i}"})
        with pytest.raises(oidc_mod.TokenInvalid):
            await o.verify(token)
    assert len(calls) == 1
    now[0] += 31
    with pytest.raises(oidc_mod.TokenInvalid):
        await o.verify(pyjwt.encode({"sub": "x"}, key, algorithm="RS256", headers={"kid": "late"}))
    assert len(calls) == 2
