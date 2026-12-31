"""L2: what a client reads when every account asked failed (gateway-runtime "Provider refusal answered when every
account refused"; change shared-plans-and-litellm-1-116 D5, test-plan 16 to 18): the provider's own error, without a
key or a name of the account's owner, in the format of the request."""

import subprocess
import uuid

import httpx
import pytest
from kcstack import COMPOSE, PROXY

PATHS = {"responses": "/v1/responses", "chat": "/v1/chat/completions", "messages": "/v1/messages"}
FAKE = "http://fake-provider:9000"
KEY = "gsk_" + "a1B2" * 10
WHO = f"key {KEY} of ana.kiss@example.com in org-AbC123dEf456"


def ask(key, model, dialect, stream):
    body = {"model": model, "stream": stream}
    body |= {"input": "hi"} if dialect == "responses" else {"messages": [{"role": "user", "content": "hi"}]}
    body |= {"max_tokens": 32} if dialect == "messages" else {}
    headers = {"Authorization": f"Bearer {key}"}
    return httpx.post(f"{PROXY}{PATHS[dialect]}", headers=headers, json=body, timeout=120)


def error(r, dialect):
    e = r.json()["error"]
    assert dialect != "messages" or r.json()["type"] == "error"
    return e


def claude(kc, name, owner="ana"):
    params = {"model": "anthropic/{aid}", "api_base": FAKE, "api_key": KEY}
    return kc.account(name, kc.id(owner), "platform", litellm_params=params)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("dialect", list(PATHS))
def test_an_overloaded_provider_is_named(kc, fake, dialect, stream):
    key = kc.key(kc.user("ben", "platform"))
    fake.set(
        claude(kc, "A"),
        status=529,
        body={"type": "error", "error": {"type": "overloaded_error", "message": f"Overloaded, {WHO}"}},
    )
    r = ask(key, kc.model, dialect, stream)
    assert r.status_code == (529 if dialect == "messages" else 503), r.text
    assert "Overloaded" in error(r, dialect)["message"] and "No account with room" not in r.text
    for secret in (KEY, "ana.kiss", "org-AbC123dEf456"):
        assert secret not in r.text + str(r.headers)


@pytest.mark.parametrize("dialect", list(PATHS))
def test_used_up_credit_is_named(kc, fake, dialect):
    key = kc.key(kc.user("ben", "platform"))
    params = {"model": "openai/{aid}", "api_base": f"{FAKE}/v1", "api_key": KEY}
    a = kc.account("A", kc.id("ana"), "platform", litellm_params=params)
    text = "You exceeded your current quota, please check your plan and billing details."
    fake.set(
        a, status=429, body={"error": {"message": text, "type": "insufficient_quota", "code": "insufficient_quota"}}
    )
    r = ask(key, kc.model, dialect, False)
    assert r.status_code == 429 and "exceeded your current quota" in error(r, dialect)["message"], r.text
    assert int(r.headers.get("retry-after", 0)) >= 1, dict(r.headers)
    r = ask(key, kc.model, dialect, False)  # the account cools down: no provider is asked
    assert r.status_code == 429 and "keyconnect_no_room" in r.text, r.text


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("dialect", list(PATHS))
def test_the_last_of_two_failures_is_answered_clean(kc, fake, dialect, stream):
    """LiteLLM retries once and does not ask the strategy again when that fails: its own error goes out."""
    key = kc.key(kc.user("ben", "platform"))
    ids = [claude(kc, "A"), claude(kc, "B", "cara")]
    for aid in ids:
        fake.set(aid, status=500, body={"type": "error", "error": {"type": "api_error", "message": f"Broken, {WHO}"}})
    r = ask(key, kc.model, dialect, stream)
    assert r.status_code == 500 and "Broken" in error(r, dialect)["message"], r.text
    for secret in (KEY, "ana.kiss", "org-AbC123dEf456"):
        assert secret not in r.text + str(r.headers)
    assert len(fake.requests()) == 2


def test_no_account_asked_stays_no_room(kc, fake):
    key = kc.key(kc.user("ben", "platform"))
    fake.set(claude(kc, "A"), status=429)
    assert "keyconnect_no_room" not in ask(key, kc.model, "chat", False).text  # closes the account
    r = ask(key, kc.model, "chat", False)
    assert r.status_code == 429 and "keyconnect_no_room" in r.text, r.text


@pytest.mark.parametrize("dialect", list(PATHS))
def test_a_refused_model_says_when_to_come_back(kc, fake, dialect):
    """A Claude subscription that refuses one model (429 without its usage headers), first and stored answer."""
    key = kc.key(kc.user("ben", "platform"))
    params = {"model": "anthropic/{aid}", "api_base": FAKE, "api_key": KEY}
    a = kc.account("A", kc.id("ana"), "platform", litellm_params=params, quota_headers="anthropic_unified")
    fake.set(a, status=429, body={"type": "error", "error": {"type": "rate_limit_error", "message": "Not this model"}})
    for calls in (1, 1):
        r = ask(key, kc.model, dialect, False)
        assert r.status_code == 429 and "Not this model" in error(r, dialect)["message"], r.text
        assert int(r.headers.get("retry-after", 0)) >= 1, dict(r.headers)
        assert len(fake.requests()) == calls


def test_the_provider_text_is_in_no_log(kc, fake):
    key = kc.key(kc.user("ben", "platform"))
    quoted = f"echo of the prompt {uuid.uuid4().hex}"
    fake.set(claude(kc, "A"), status=500, body={"type": "error", "error": {"type": "api_error", "message": quoted}})
    for dialect in PATHS:
        for stream in (False, True):
            assert ask(key, kc.model, dialect, stream).status_code in (429, 500)
    out = subprocess.run(
        [*COMPOSE, "logs", "--no-color", "litellm", "litellm-b"], capture_output=True, text=True, check=True
    )
    assert "litellm" in out.stdout and quoted not in out.stdout + out.stderr


@pytest.mark.parametrize("dialect", list(PATHS))
def test_an_unreachable_provider_is_named_and_closes_the_account(kc, fake, dialect):
    key = kc.key(kc.user("ben", "platform"))
    params = {"model": "anthropic/{aid}", "api_base": "http://fake-provider:9999", "api_key": KEY}  # nobody listens
    a = kc.account("A", kc.id("ana"), "platform", litellm_params=params)
    r = ask(key, kc.model, dialect, False)
    assert r.status_code == 500 and "Cannot connect to the provider" in error(r, dialect)["message"], r.text
    assert "fake-provider" not in r.text and int(kc.r.hget(f"kc:cool:{a}", "until_ms") or 0) > kc.now_ms()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("dialect", list(PATHS))
def test_a_dropped_connection_is_tried_once_more(kc, fake, dialect, stream):
    """The provider closed an idle connection as the request went out: nobody notices, the account stays open."""
    key = kc.key(kc.user("ben", "platform"))
    params = {"model": "openai/{aid}", "api_base": "http://fake-provider:9001/v1", "api_key": KEY}
    a = kc.account("A", kc.id("ana"), "platform", litellm_params=params)
    fake.set(a, drop=1)
    r = ask(key, kc.model, dialect, stream)
    assert r.status_code == 200 and "fake" in r.text and "answer" in r.text, r.text
    assert not kc.r.exists(f"kc:cool:{a}")


def test_a_line_that_stays_bad_is_a_failure(kc, fake):
    key = kc.key(kc.user("ben", "platform"))
    params = {"model": "openai/{aid}", "api_base": "http://fake-provider:9001/v1", "api_key": KEY}
    a = kc.account("A", kc.id("ana"), "platform", litellm_params=params)
    fake.set(a, drop=9)
    r = ask(key, kc.model, "chat", False)
    assert r.status_code == 500 and "no_room" not in r.text, r.text
    assert int(kc.r.hget(f"kc:cool:{a}", "until_ms") or 0) > kc.now_ms()
