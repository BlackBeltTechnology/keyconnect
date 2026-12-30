"""One conversation id for KeyConnect and LiteLLM (gateway-runtime "Conversation key", "LiteLLM gets the conversation
id"; change align-conversation-id). The pin keys are literals recorded before that change: a running conversation keeps
its account over the upgrade."""

import re

import litellm.constants
import pytest
from keyconnect_plugin import convkey

UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
CLAUDE_SESSION = "5f0c1b9e-0000-4000-8000-000000000001"
CLAUDE_USER = f'{{"device_id":"d","account_uuid":"","session_id":"{CLAUDE_SESSION}"}}'
HI = {"input": [{"role": "user", "content": "hi"}]}


def req(headers=None, **body):
    return {**HI, **body, "proxy_server_request": {"headers": headers or {}}}


def conv(data, key="kh"):
    return convkey.conv_hash(data, key)


SESSIONS = {
    "PI": "7bd12c89-417d-928d-b249-8f427e0434ef",
    "CODEX": "566166cb-e394-2d1d-bdc5-61cdd73c8210",
    "CLAUDE": "f15b052c-7400-01f8-590c-5e20137af013",
    "FIRST": "ca067ed3-89fd-4bbf-f0ab-3e9b6cb5f43b",
}


# ---------------------------------------------------------------- pins before the change
@pytest.mark.parametrize(
    ("data", "pin", "session"),
    [
        (
            req(
                {"session-id": "0199-abc", "x-client-request-id": "0199-abc"},
                prompt_cache_key="0199-abc",
            ),
            "6bc7fa7a1a5c4a387d5612629c78de20",
            "PI",
        ),
        (
            req({"session-id": "0199-cdx", "thread-id": "0199-cdx"}, prompt_cache_key="0199-cdx"),
            "a8f81a317e0ff8f0e0c25c5ecb4ff057",
            "CODEX",
        ),
        (
            req({"x-claude-code-session-id": CLAUDE_SESSION}, metadata={"user_id": CLAUDE_USER}),
            "74eaa5e6eb33380283e728b045d9a1e9",
            "CLAUDE",
        ),
        (req(), "ae8550501af42c92f2e7f57b6d1b2be8", "FIRST"),
    ],
    ids=["pi", "codex", "claude-code", "no-id"],
)
def test_earlier_pins_and_their_session_ids(data, pin, session):
    assert conv(data) == pin
    assert convkey.session_id(pin, "kh") == SESSIONS[session]


# ---------------------------------------------------------------- order of sources, strongest first
SOURCES = [
    {"session_id": "a-top"},
    {"prompt_cache_key": "b-pck"},
    {"h": {"session-id": "c-1"}},
    {"h": {"session_id": "c-2"}},
    {"h": {"x-opencode-session": "c-3"}},
    {"h": {"x-session-affinity": "c-4"}},
    {"h": {"X-Claude-Code-Session-Id": "c-5"}},
    {"h": {"X-Session-Id": "c-6"}},
    {"h": {"x-litellm-session-id": "c-7"}},
    {"metadata": {"user_id": "user_x_account_y_session_z"}},
    {"litellm_metadata": {"litellm_caller_session_id": "e-1"}},
    {"litellm_session_id": "e-2"},
    {"litellm_metadata": {"session_id": "e-3"}},
    {},
]


def both(a, b):
    h = {**b.get("h", {}), **a.get("h", {})}
    meta = {**(b.get("litellm_metadata") or {}), **(a.get("litellm_metadata") or {})}
    body = {k: v for s in (b, a) for k, v in s.items() if k not in ("h", "litellm_metadata")}
    return req(h, **body, **({"litellm_metadata": meta} if meta else {}))


@pytest.mark.parametrize("n", range(len(SOURCES) - 1))
def test_the_earlier_source_wins(n):
    first = conv(both(SOURCES[n], {}))
    assert first != conv(req())
    for later in SOURCES[n + 1 :]:
        assert conv(both(SOURCES[n], later)) == first


def test_metadata_session_id_counts():
    assert conv(req(metadata={"session_id": "m"})) == conv(req(litellm_session_id="m")) != conv(req())


@pytest.mark.parametrize("user", ["anna", {"id": "anna"}])
def test_a_user_id_without_a_session_is_no_conversation(user):
    assert conv(req(metadata={"user_id": user})) == conv(req())


def test_request_ids_and_parent_sessions_are_not_conversations():
    assert conv(req({"x-client-request-id": "r-1"})) == conv(req())
    # LiteLLM takes opencode's x-parent-session-id for the session
    parent = req({"x-parent-session-id": "parent-0001"}, litellm_session_id="parent-0001")
    assert conv(parent) == conv(req())
    child = req({"x-parent-session-id": "parent-0001", "x-session-id": "child-0001"}, litellm_session_id="parent-0001")
    assert conv(child) == conv(req({"x-session-id": "child-0001"}))


def test_a_trace_header_is_not_a_conversation():
    def turn(trace, **kw):
        return req({"x-litellm-trace-id": trace}, litellm_session_id=trace, metadata={"session_id": trace, **kw})

    assert conv(turn("t-1")) == conv(turn("t-2")) == conv(req())
    # LiteLLM keeps the session the trace header displaced
    kept = [conv(turn(t, litellm_caller_session_id=s)) for t, s in (("t-1", "s-1"), ("t-2", "s-1"), ("t-3", "s-2"))]
    assert kept[0] == kept[1] != kept[2]


@pytest.mark.parametrize("where", ["metadata", "litellm_metadata"])
def test_an_id_litellm_made_up_is_ignored(where):
    data = req(litellm_session_id="g", **{where: {"session_id": "g", "litellm_session_id_generated": True}})
    assert conv(data) == conv(req())


def test_litellm_field_names():
    assert litellm.constants.SESSION_ID_GENERATED_METADATA_KEY == convkey.GENERATED
    assert litellm.constants.CALLER_SESSION_ID_METADATA_KEY == convkey.CALLER_SESSION


# ---------------------------------------------------------------- no id at all
@pytest.mark.parametrize(
    "body",
    [{"input": "hi"}, {"input": ["hi", "there"]}, {"prompt": "hi"}, {"prompt": ["hi"]}, {"messages": HI["input"]}],
)
def test_first_message_shapes(body):
    a, b = conv({**body, "litellm_call_id": "1"}), conv({**body, "litellm_call_id": "2"})
    assert a == b != conv({k: ["other"] if isinstance(v, list) else "other" for k, v in body.items()})


def test_nothing_to_go_by_is_its_own_conversation():
    assert conv({"input": [], "litellm_call_id": "1"}) != conv({"input": [], "litellm_call_id": "2"})


# ---------------------------------------------------------------- the value
@pytest.mark.parametrize("value", ["a", "a" * 64, "a" * 300, "a\nb", "a\n", "anna.schmidt@example.com", "űő"])
def test_the_session_id_is_a_uuid_without_client_text(value):
    a, b = (convkey.session_id(conv(req(prompt_cache_key=value), k), k) for k in ("ana-key", "ben-key"))
    assert UUID.fullmatch(a) and UUID.fullmatch(b)
    assert a != b
    assert a == convkey.session_id(conv(req(prompt_cache_key=value), "ana-key"), "ana-key")
