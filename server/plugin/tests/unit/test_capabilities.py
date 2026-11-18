"""L1: capability table, ignorable-fields allowlist, drift check (protocol-conformance; tasks 4.1, 4.17, 4.18)."""

import logging

import litellm
import pytest
from keyconnect_plugin import capabilities as cap
from keyconnect_plugin.events import Dialect

R = Dialect.RESPONSES


def five_items(fourth):
    msg = {"role": "user", "content": [{"type": "input_text", "text": "hi"}]}
    return {"input": [msg, msg, msg, {"role": "user", "content": [fourth]}, msg]}


@pytest.mark.parametrize("bad", ["input_audio", "foo_bar"])
def test_e182_unsupported_content_type_named(bad):
    # 4.17 (E182) logic: item 4 content input_audio (unsupported by Claude) / an unknown type -> refused, named
    with pytest.raises(cap.Unsupported) as ei:
        cap.check(five_items({"type": bad}), R, "anthropic")
    assert ei.value.type_name == bad and bad in str(ei.value)


def test_unknown_or_unbridged_item_types_refused():
    for t, family in (("foo_bar", "anthropic"), ("computer_call_output", "anthropic")):
        with pytest.raises(cap.Unsupported) as ei:
            cap.check({"input": [{"type": t, "call_id": "c"}]}, R, family)
        assert ei.value.type_name == t
    for t in ("computer_call_output", "foo_bar"):  # native: forwarded as sent
        cap.check({"input": [{"type": t, "call_id": "c"}]}, R, "openai")


def test_pi_shapes_pass():
    data = {
        "input": [
            {
                "role": "user",
                "content": [{"type": "input_text", "text": "hi"}, {"type": "input_image", "image_url": "x"}],
            },
            {"type": "reasoning", "id": "rs", "summary": [], "encrypted_content": "e"},
            {"type": "function_call", "call_id": "c", "name": "f", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "c", "output": "ok"},
            {"role": "assistant", "content": [{"type": "output_text", "text": "x"}]},
        ]
    }
    for family in ("anthropic", "google", "openai", "zai"):
        cap.check(data, R, family)


def test_chat_parts_checked():
    msgs = {"messages": [{"role": "user", "content": [{"type": "text", "text": "x"}, {"type": "input_audio"}]}]}
    with pytest.raises(cap.Unsupported) as ei:
        cap.check(msgs, Dialect.CHAT, "anthropic")
    assert ei.value.type_name == "input_audio"
    cap.check(msgs, Dialect.CHAT, "google")


def test_ignorable_fields_popped_or_passed_and_logged(caplog):
    data = {"store": False, "include": ["reasoning.encrypted_content"], "prompt_cache_key": "k", "temperature": 1}
    with caplog.at_level(logging.DEBUG, "keyconnect"):
        done = cap.apply_ignorable(data, R, "anthropic")
    assert done == {"store": "pass", "include": "pass", "prompt_cache_key": "pop"}
    assert "prompt_cache_key" not in data and data["temperature"] == 1
    assert "prompt_cache_key=pop" in caplog.text and "include=pass" in caplog.text
    data = {"store": False}
    assert cap.apply_ignorable(data, Dialect.CHAT, "anthropic") == {"store": "pop"} and data == {}
    data = {"store": False, "prompt_cache_key": "k"}
    assert cap.apply_ignorable(data, Dialect.CHAT, "openai") == {"store": "pass"} and "prompt_cache_key" in data


def test_e183_drift_names_provider_and_type():
    # 4.18 (E183): catalog marks a model image-capable, the table says no image for its provider -> named
    catalog = {"deepseek/deepseek-vl": {"litellm_provider": "deepseek", "supports_vision": True}}
    table = {**cap.CONTENT, "deepseek": cap.TEXT}
    assert cap.drift(table, catalog) == ["deepseek input_image"]


def test_checked_in_table_has_no_drift_against_the_pinned_catalog():
    # 4.18 (E183): the CI drift test (LiteLLM's bundled map; the served map adds models.dev flags at runtime)
    assert cap.drift(cap.CONTENT, litellm.model_cost) == []
