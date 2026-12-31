"""Conformance (gateway-runtime "LiteLLM gets the conversation id"; change align-conversation-id): the headers real
clients send, through the stack to a provider that refuses a request without its session header, as OpenCode does."""

import uuid

import httpx
import pytest
from kcstack import FAKE, LITELLM, wait_until

URL = LITELLM["a"]
HEADER = "x-opencode-session"
PATHS = {"messages": "/v1/messages", "responses": "/v1/responses", "chat": "/v1/chat/completions"}


def pi_responses(s):
    return "responses", {"session-id": s, "x-client-request-id": s}, {"prompt_cache_key": s}


def pi_chat(s):
    return "chat", {"session-id": s}, {}


def codex(s):
    ua = "codex_cli_rs/0.150.0 (Mac OS 26.1.0; arm64) iTerm.app"
    return "responses", {"session-id": s, "thread-id": s, "user-agent": ua}, {"prompt_cache_key": s}


def claude_code(s):
    user = f'{{"device_id":"d","account_uuid":"","session_id":"{s}"}}'
    headers = {"x-claude-code-session-id": s, "x-client-request-id": str(uuid.uuid4())}
    return "messages", headers, {"metadata": {"user_id": user}}


def opencode(s):
    return "chat", {"x-session-id": s, "x-session-affinity": s, "x-parent-session-id": "parent-0001"}, {}


CLIENTS = [pi_responses, pi_chat, codex, claude_code, opencode]


def send(key, model, dialect, headers=None, text="hi", **body):
    if dialect == "responses":
        body = {"input": text, **body}
    else:
        body = {"messages": [{"role": "user", "content": text}], **body}
        body |= {"max_tokens": 32} if dialect == "messages" else {}
    headers = {"Authorization": f"Bearer {key}", **(headers or {})}
    return httpx.post(f"{URL}{PATHS[dialect]}", headers=headers, json={"model": model, **body}, timeout=60)


@pytest.fixture
def strict(kc, fake):
    """An OpenCode Go account on the fake provider, which refuses a request without `x-opencode-session`."""
    params = {"model": "opencode_go/{aid}", "api_base": "http://fake-provider:9000/v1", "api_key": "fake"}
    aid = kc.account("O", kc.id("ana"), "platform", litellm_params=params)
    fake.set(aid, require_header=HEADER)
    return aid


def sessions(fake):
    return [r["headers"].get(HEADER) for r in fake.requests()]


@pytest.mark.parametrize("client", CLIENTS, ids=lambda c: c.__name__)
def test_a_client_session_reaches_the_provider(kc, fake, strict, client):
    key = kc.key(kc.user("ben", "platform"))
    for session in ("0199aaaa-0001", "0199aaaa-0001", "0199aaaa-0002"):
        dialect, headers, body = client(session)
        r = send(key, kc.model, dialect, headers, **body)
        assert r.status_code == 200, r.text
    ids = sessions(fake)
    assert len(ids) == 3 and ids[0] == ids[1] != ids[2]
    assert "0199aaaa" not in "".join(ids)


@pytest.mark.parametrize("dialect", ["chat", "responses", "messages"])
def test_a_plain_sdk_client_goes_by_its_first_message(kc, fake, strict, dialect):
    key = kc.key(kc.user("ben", "platform"))
    for text in ("hi", "hi", "something else"):
        r = send(key, kc.model, dialect, {"x-client-request-id": str(uuid.uuid4())}, text=text)
        assert r.status_code == 200, r.text
    ids = sessions(fake)
    assert ids[0] == ids[1] != ids[2]


def test_two_people_on_one_account_have_two_sessions(kc, fake, strict):
    for name in ("ben", "cara"):
        r = send(kc.key(kc.user(name, "platform")), kc.model, "responses", prompt_cache_key="my-app")
        assert r.status_code == 200, r.text
    ids = sessions(fake)
    assert len(set(ids)) == 2


def answers(kc) -> set[str]:
    return set(kc.r.scan_iter(match="kc:pinresp:*"))


def test_a_follow_up_by_response_id_keeps_its_account(kc, fake):
    """A provider with a Responses API of its own: LiteLLM wraps its answer id differently."""
    params = {"model": "openai/{aid}", "api_base": "http://fake-provider:9000/v1", "api_key": "fake"}
    for name in "AB":
        kc.account(name, kc.id("ana"), "platform", litellm_params=params)
    key = kc.key(kc.user("ben", "platform"))
    before, recorded = set(kc.r.scan_iter(match="kc:pin:*")), answers(kc)
    first = send(key, kc.model, "responses", {"session-id": "0199aaaa-0004"})
    assert first.status_code == 200, first.text
    assert wait_until(lambda: answers(kc) - recorded, timeout=10)
    r = send(key, kc.model, "responses", text="more", previous_response_id=first.json()["id"])
    assert r.status_code == 200, r.text
    assert len(set(kc.r.scan_iter(match="kc:pin:*")) - before) == 1


def test_a_follow_up_whose_turns_are_not_stored_is_refused(kc, fake, strict):
    """gateway-runtime "Follow-up without its earlier turns refused": a chat-only provider can't look them up."""
    key = kc.key(kc.user("ben", "platform"))
    recorded = answers(kc)
    first = send(key, kc.model, "responses", {"session-id": "0199aaaa-0003"})
    assert first.status_code == 200, first.text
    assert wait_until(lambda: answers(kc) - recorded, timeout=10)  # written after the answer
    previous = first.json()["id"]
    r = send(key, kc.model, "responses", text="more", previous_response_id=previous)
    assert r.status_code == 400 and "Previous response" in r.text, r.text
    assert len(fake.requests()) == 1  # no answer without the history
    whole = [{"role": "user", "content": "hi"}, *first.json()["output"], {"role": "user", "content": "more"}]
    r = send(key, kc.model, "responses", text=whole, previous_response_id=previous)
    assert r.status_code == 200, r.text
    ids = sessions(fake)
    assert ids[0] == ids[1]


def test_the_fake_accepts_no_other_session_header(kc, fake, strict):
    r = httpx.post(
        f"{FAKE}/v1/chat/completions",
        headers={"x-session-affinity": "s", "session-id": "s"},
        json={"model": strict, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 400 and r.json()["error"]["type"] == "MissingSessionID"


@pytest.mark.parametrize(
    "body",
    [
        {"extra_headers": {"openai-organization": "org-x"}},
        {"provider_affinity_header": "openai-organization", "session_id": "org-x"},
        {"provider_specific_header": {"custom_llm_provider": "opencode_go", "extra_headers": {"x-org": "org-x"}}},
        {"headers": {"openai-organization": "org-x"}},
        {"organization": "org-x"},
    ],
    ids=lambda b: next(iter(b)),
)
def test_a_body_cannot_set_provider_headers(kc, fake, strict, body):
    r = send(kc.key(kc.user("ben", "platform")), kc.model, "chat", **body)
    assert not any("org-x" in r["headers"].values() for r in fake.requests())
    assert r.status_code == (200 if "headers" in body else 400), r.text  # LiteLLM strips `headers` itself
