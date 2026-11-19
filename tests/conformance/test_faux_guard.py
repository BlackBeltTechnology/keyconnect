"""Host guard of the faux round-trip suite (X502, no stack): a deployment aimed at a non-fake host, a request that
reached another host and a suite request missing from the fake's log each fail the case, naming it."""

import pytest
from faux_cases import Case, Scenario, Turn, _host_guard, evaluate
from faux_world import check_target

CASE = Case(
    "guard-claude-anthropic-messages-stream-text",
    "claude",
    "anthropic-messages",
    "stream",
    Scenario("text", [Turn({"blocks": [["text", "hi"]]})]),
)
DRIVER = {"context": {"systemPrompt": "s", "messages": [{"role": "user", "content": "u", "timestamp": 0}]}}


def test_deployment_aimed_at_a_real_host_is_named():
    with pytest.raises(AssertionError, match=r"api\.anthropic\.com"):
        check_target({"model": "anthropic/x", "api_base": "https://api.anthropic.com"}, "dep-A: ")
    with pytest.raises(AssertionError, match="no api_base"):
        check_target({"model": "anthropic/x"})
    check_target({"api_base": "http://fake-provider:9000/v1"})


def test_request_to_another_host_is_named():
    upstream = [{"path": "/v1/messages", "headers": {"host": "api.anthropic.com"}, "body": {"model": "m"}}]
    assert _host_guard(upstream, "anthropic") == [
        "request to a host other than the fake: api.anthropic.com /v1/messages"
    ]


def test_request_missing_from_the_fake_log_fails():
    message = {"role": "assistant", "content": [{"type": "text", "text": "hi"}], "stopReason": "stop"}
    message["usage"] = {"input": 12, "output": 7}
    result = {"turns": [{"message": message, "upstream": [], "client": [], "error": None}]}
    scripts = [{"content": [{"type": "text", "text": "hi"}], "stopReason": "stop", "usage": {"input": 12, "output": 7}}]
    problems = evaluate(CASE, scripts, result, DRIVER)
    assert any("the fake received no request" in p for p in problems), problems


def test_plugin_level_fixture_is_current():
    # the L1 subset (E5004) replays the same pi-ai faux scripts without node
    import json
    import os

    from faux_cases import PLUGIN_FIXTURE, plugin_fixture

    want = plugin_fixture()
    if os.environ.get("KC_FAUX_WRITE") == "1":
        PLUGIN_FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        PLUGIN_FIXTURE.write_text(json.dumps(want, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(PLUGIN_FIXTURE.read_text()) == want, "run with KC_FAUX_WRITE=1"
