"""LiteLLM touchpoint test (protocol-conformance "Routing touchpoint tests", X123 / 4.32): every LiteLLM internal
the plugin relies on (docs/architecture.md section 5) and every `CustomLogger` hook it overrides exists in the
installed LiteLLM. A bump that removes one fails here, naming it, and the bump PR cannot merge (CI L1)."""

import inspect
import re
from pathlib import Path

import pytest
from keyconnect_plugin import hooks
from litellm.integrations.custom_logger import CustomLogger
from litellm.llms.base_llm.anthropic_messages.transformation import BaseAnthropicMessagesConfig
from litellm.router import CustomRoutingStrategyBase, Router

TOUCHPOINTS = [
    (Router, "set_custom_routing_strategy"),
    (Router, "_core_async_get_available_deployment"),
    (CustomRoutingStrategyBase, "async_get_available_deployment"),
    (BaseAnthropicMessagesConfig, "should_retry_anthropic_messages_on_http_error"),
]


def _overridden_hooks() -> list[str]:
    src = Path(inspect.getfile(hooks)).read_text()
    return sorted(set(re.findall(r"async def (async_\w+)\(", src)) - {"async_get_available_deployment"})


def missing() -> list[str]:
    out = [f"{cls.__name__}.{name}" for cls, name in TOUCHPOINTS if not callable(getattr(cls, name, None))]
    out += [f"CustomLogger.{name}" for name in _overridden_hooks() if not callable(getattr(CustomLogger, name, None))]
    return out


def test_every_touchpoint_exists_in_the_installed_litellm():
    assert len(_overridden_hooks()) >= 6
    assert missing() == []


@pytest.mark.parametrize("cls, name", [(Router, "set_custom_routing_strategy"), (CustomLogger, "async_pre_call_hook")])
def test_a_removed_touchpoint_is_named(monkeypatch, cls, name):
    monkeypatch.setattr(cls, name, None)  # removed upstream (may live on a base class)
    assert missing() == [f"{cls.__name__}.{name}"]
