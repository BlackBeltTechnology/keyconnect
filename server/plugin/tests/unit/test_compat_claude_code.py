"""Claude Code compat (design D2 amendment, gateway-runtime "Claude Code compat for Claude subscriptions"): on Claude
subscription (OAuth `sk-ant-oat`) deployments the identity line goes in as a separate first system block and the
Claude Code headers are added; Claude Code's own requests, Anthropic API-key and Z.ai deployments stay untouched.
`apply` is pure over the deployment-level kwargs LiteLLM hands `async_pre_call_deployment_hook`."""

import copy

import pytest
from keyconnect_plugin.compat import claude_code as cc

OAT = "sk-ant-oat01-secret"
IDENTITY = "You are Claude Code, Anthropic's official CLI for Claude."
ON = cc.Settings()


def chat(**kw):
    return {
        "model": "anthropic/claude-haiku-5-5",
        "api_key": OAT,
        "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}],
        **kw,
    }


def messages(system=None, **kw):
    body = {"model": "anthropic/claude-haiku-5-5", "api_key": OAT, "messages": [{"role": "user", "content": "hi"}]}
    if system is not None:
        body["system"] = system
    return {**body, **kw}


def ident_block():
    return {"type": "text", "text": IDENTITY}


def test_defaults():
    assert ON.enabled is True
    assert ON.identity == IDENTITY
    assert ON.version and "\n" not in ON.version
    assert ON.user_agent == f"claude-cli/{ON.version} (external, cli)"


# ---------------------------------------------------------------- which deployments


@pytest.mark.parametrize(
    "kw",
    [
        {"model": "anthropic/claude-haiku-5-5", "api_key": OAT},
        {"model": "claude-haiku-5-5", "custom_llm_provider": "anthropic", "api_key": OAT},
    ],
)
def test_claude_subscription_deployments(kw):
    assert cc.is_claude_subscription(kw)


@pytest.mark.parametrize(
    "kw",
    [
        {"model": "anthropic/claude-haiku-5-5", "api_key": "sk-ant-api03-key"},  # Anthropic API key
        {"model": "anthropic/glm-4.6", "api_key": "zai.key", "api_base": "https://api.z.ai/api/anthropic"},  # Z.ai
        {"model": "openai/gpt-5", "api_key": OAT},
        {"model": "anthropic/claude-haiku-5-5"},
    ],
)
def test_other_deployments_untouched(kw):
    assert not cc.is_claude_subscription(kw)
    body = {**kw, "messages": [{"role": "user", "content": "hi"}], "system": "S"}
    assert cc.apply(copy.deepcopy(body), "anthropic_messages", {}, ON) is None
    assert cc.apply(copy.deepcopy(body), "acompletion", {}, ON) is None


# ---------------------------------------------------------------- identity block per dialect


def test_chat_completions_identity_is_a_separate_first_system_message():
    kw = chat()
    before = copy.deepcopy(kw)
    out = cc.apply(kw, "acompletion", {}, ON)
    assert out is not None
    assert out["messages"][0] == {"role": "system", "content": [ident_block()]}
    assert out["messages"][1:] == before["messages"]  # the client's system prompt intact after it
    assert kw == before  # the caller's kwargs are not mutated


def test_chat_completions_without_system_prompt():
    kw = chat(messages=[{"role": "user", "content": "hi"}])
    out = cc.apply(kw, "acompletion", {}, ON)
    assert out["messages"] == [{"role": "system", "content": [ident_block()]}, {"role": "user", "content": "hi"}]


@pytest.mark.parametrize(
    "system, expected_rest",
    [
        ("Be brief.", [{"type": "text", "text": "Be brief."}]),
        (
            [{"type": "text", "text": "A", "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": "B"}],
            [{"type": "text", "text": "A", "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": "B"}],
        ),
        (None, []),
    ],
)
def test_messages_identity_is_a_separate_first_system_block(system, expected_rest):
    out = cc.apply(messages(system), "anthropic_messages", {}, ON)
    assert out["system"] == [ident_block(), *expected_rest]


def test_cache_breakpoints_kept_and_none_added():
    # Anthropic allows 4 cache_control breakpoints: the constant identity prefix carries none, so the client's own
    # breakpoints (and their count) are what they were; the cached prefix stays stable request after request
    system = [{"type": "text", "text": f"S{i}", "cache_control": {"type": "ephemeral"}} for i in range(4)]
    out = cc.apply(messages(copy.deepcopy(system)), "anthropic_messages", {}, ON)
    assert out["system"][1:] == system
    assert "cache_control" not in out["system"][0]
    marked = [m for m in chat()["messages"]]
    marked[0] = {"role": "system", "content": [{"type": "text", "text": "S", "cache_control": {"type": "ephemeral"}}]}
    out = cc.apply(chat(messages=marked), "acompletion", {}, ON)
    assert out["messages"][1] == marked[0] and "cache_control" not in out["messages"][0]["content"][0]


def test_responses_level_call_is_left_to_the_bridge():
    # the Responses bridge calls acompletion for Claude; that call gets the block (one block, not two)
    kw = {"model": "anthropic/claude-haiku-5-5", "api_key": OAT, "input": "hi", "instructions": "Be brief."}
    assert cc.apply(kw, "aresponses", {}, ON) is None


# ---------------------------------------------------------------- headers


def test_headers_added_and_betas_merged():
    kw = messages("S", extra_headers={"Anthropic-Beta": "interleaved-thinking-2025-05-14,oauth-2025-04-20"})
    kw["headers"] = {"anthropic-beta": "context-management-2025-06-27", "x-pi-session": "abc"}
    out = cc.apply(kw, "anthropic_messages", {}, ON)
    h = out["extra_headers"]
    assert h["user-agent"] == f"claude-cli/{ON.version} (external, cli)"
    assert h["x-app"] == "cli"
    betas = h["anthropic-beta"].split(",")
    assert betas[:2] == ["claude-code-20250219", "oauth-2025-04-20"]
    assert set(betas) == {
        "claude-code-20250219",
        "oauth-2025-04-20",
        "interleaved-thinking-2025-05-14",
        "context-management-2025-06-27",
    }
    assert len(betas) == len(set(betas))
    assert [k for k in h if k.lower() == "anthropic-beta"] == ["anthropic-beta"]
    # forwarded client headers stay; the ones compat owns carry the same values in both places (no conflict)
    assert out["headers"] == {"x-pi-session": "abc", **{k: h[k] for k in ("user-agent", "x-app", "anthropic-beta")}}


def test_extra_headers_from_config():
    s = cc.parse({"headers": {"X-Extra": "1", "anthropic-beta": "fine-grained-tool-streaming-2025-05-14"}})
    out = cc.apply(messages("S"), "anthropic_messages", {}, s)
    assert out["extra_headers"]["x-extra"] == "1"
    assert out["extra_headers"]["anthropic-beta"].split(",") == [
        "claude-code-20250219",
        "oauth-2025-04-20",
        "fine-grained-tool-streaming-2025-05-14",
    ]


# ---------------------------------------------------------------- skip: Claude Code itself, disabled


@pytest.mark.parametrize("ua", ["claude-cli/2.1.327 (external, cli)", "Claude-CLI/2.1.327 (external, sdk-cli)"])
def test_claude_code_client_is_skipped(ua):
    assert cc.apply(messages("S"), "anthropic_messages", {"user-agent": ua}, ON) is None


def test_identity_already_first_is_skipped():
    for system in (IDENTITY, [ident_block(), {"type": "text", "text": "more"}]):
        assert cc.apply(messages(system), "anthropic_messages", {}, ON) is None
    kw = chat(messages=[{"role": "system", "content": IDENTITY}, {"role": "user", "content": "hi"}])
    assert cc.apply(kw, "acompletion", {}, ON) is None
    # Claude Code's billing-header block may come before it
    billing = {"type": "text", "text": "x-anthropic-billing-header: cc_version=2.1.327; cc_entrypoint=cli;"}
    assert cc.apply(messages([billing, ident_block()]), "anthropic_messages", {}, ON) is None


def test_applied_twice_adds_one_block():
    once = cc.apply(messages("S"), "anthropic_messages", {}, ON)
    assert cc.apply(once, "anthropic_messages", {}, ON) is None


def test_disabled_changes_nothing():
    off = cc.parse({"enabled": False})
    assert cc.apply(messages("S"), "anthropic_messages", {}, off) is None
    assert cc.apply(chat(), "acompletion", {}, off) is None


# ---------------------------------------------------------------- config


def test_parse_config():
    s = cc.parse({"enabled": True, "identity": "You are X.", "version": "2.2.0", "headers": {"X-A": "b"}})
    assert (s.enabled, s.identity, s.version, dict(s.headers)) == (True, "You are X.", "2.2.0", {"x-a": "b"})
    assert cc.parse(None) == ON and cc.parse({}) == ON
    assert cc.parse(cc.to_json(s)) == s  # the mirrored JSON round-trips


@pytest.mark.parametrize(
    "raw, why",
    [
        ({"enabled": "yes"}, "enabled"),
        ({"identity": ""}, "identity"),
        ({"identity": "a\nb"}, "CR/LF"),
        ({"version": "2.1\r\n"}, "CR/LF"),
        ({"version": "2.1 beta"}, "version"),
        ({"headers": {"Authorization": "Bearer x"}}, "authorization"),
        ({"headers": {"x-api-key": "k"}}, "x-api-key"),
        ({"headers": {"X-A": "b\r\nX-Evil: 1"}}, "CR/LF"),
        ({"headers": {"bad name": "v"}}, "header name"),
        ({"headers": {"anthropic-beta": "-oauth-2025-04-20"}}, "additive"),
        ({"headers": ["x"]}, "headers"),
        ({"unknown": 1}, "unknown"),
    ],
)
def test_invalid_config_refused(raw, why):
    with pytest.raises(ValueError, match=why):
        cc.parse(raw)
