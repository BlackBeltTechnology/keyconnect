"""L1: LiteLLM's /v1/messages handler must never strip thinking blocks and re-send (D2, conformance 4.10)."""

import httpx
from keyconnect_plugin import thinking_guard
from litellm.llms.base_llm.anthropic_messages.transformation import BaseAnthropicMessagesConfig


def err(text: str, status: int = 400) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return httpx.HTTPStatusError("x", request=req, response=httpx.Response(status, text=text, request=req))


class Cfg(BaseAnthropicMessagesConfig):  # abstract members are not used by the retry decision
    pass


Cfg.__abstractmethods__ = frozenset()


def test_installed_on_import_of_the_hooks():
    import keyconnect_plugin.hooks  # noqa: F401

    assert thinking_guard.installed()


def test_invalid_thinking_signature_is_not_retried():
    thinking_guard.install()
    for text in (
        "messages.1.content.0: Invalid `signature` in `thinking` block",
        "messages.1.content.0.thinking: each thinking block must contain thinking",
        "messages.1.content.0: Invalid `signature` in `thinking` block. The block is bound to a different "
        "conversation.",
    ):
        assert Cfg().should_retry_anthropic_messages_on_http_error(err(text), {}, {}) is False


def test_other_retry_reasons_keep_litellm_behaviour():
    thinking_guard.install()
    body = {"tools": [{"name": "t", "strict": True, "input_schema": {"type": "object"}}]}
    assert Cfg().should_retry_anthropic_messages_on_http_error(
        err("Too many strict tools (30)"), {"drop_params": True}, body
    ) is thinking_guard.ORIGINAL(Cfg(), err("Too many strict tools (30)"), {"drop_params": True}, body)
    thinking_guard.install()  # idempotent
    assert thinking_guard.installed()


def test_signature_guard_installed_by_the_hooks_import():
    from keyconnect_plugin import signature_guard

    assert signature_guard.installed()
