"""Spike 2.8: which plugin hooks run on /v1/messages (native Claude passthrough and the adapter to other providers)
and on non-streamed answers, compared with /v1/responses and /v1/chat/completions. The probe callback
(tests/spikes/protocol/plugin/kc_spike_probe.py) records every hook call in redis-kc.
"""

import json
import pathlib
import time

import pytest
from kcspike import TARGETS, call, upstream_dialect

pytestmark = pytest.mark.spike

MATRIX = [
    (route, target, stream)
    for route in ("messages", "responses", "chat")
    for target in TARGETS
    for stream in (False, True)
]
RESULTS: dict = {}
SSE = json.loads((pathlib.Path(__file__).parents[2] / "conformance/fixtures/openai-responses-text.json").read_text())[
    "sse"
]


@pytest.mark.parametrize(
    ("route", "target", "stream"), MATRIX, ids=[f"{r}-{t}-{'stream' if s else 'json'}" for r, t, s in MATRIX]
)
def test_hooks_per_route(route, target, stream, fake, probe, master_key, deploy, save_capture):
    dep = deploy(TARGETS[target][0])
    if stream and upstream_dialect(route, target) == "responses":
        fake.set("*", sse=SSE)  # the fake provider streams Responses only from a recorded fixture
    probe.reset()
    resp = call(master_key, route, dep, stream)
    assert resp["status"] == 200, resp
    time.sleep(1.0)  # logging hooks run after the response
    ev = probe.events()
    hooks = [e["hook"] for e in ev]
    detail = {e["hook"]: {k: v for k, v in e.items() if k not in ("hook", "at", "conv")} for e in ev}
    RESULTS[f"{route}-{target}-{'stream' if stream else 'json'}"] = {
        "upstream_path": fake.requests()[-1]["path"],
        "hooks": hooks,
        "detail": detail,
        "client_events": resp.get("events"),
    }
    save_capture("2.8-hooks-per-route", RESULTS)
    assert "pre_call" in hooks
    if stream:
        assert "streaming_iterator" in hooks, hooks
    else:
        assert "post_call_success" in hooks, hooks


def test_hooks_on_count_tokens(fake, probe, master_key, deploy, save_capture):
    """Claude Code also calls /v1/messages/count_tokens: which hooks see it, and does it reach the provider?"""
    import httpx
    from kcstack import PROXY

    dep = deploy(TARGETS["anthropic"][0])
    probe.reset()
    r = httpx.post(
        f"{PROXY}/v1/messages/count_tokens",
        json={"model": dep, "messages": [{"role": "user", "content": "hi"}]},
        headers={"Authorization": f"Bearer {master_key}", "anthropic-version": "2023-06-01"},
        timeout=30,
    )
    time.sleep(1.0)
    RESULTS["count_tokens"] = {
        "status": r.status_code,
        "body": r.text[:300],
        "hooks": probe.hooks(),
        "upstream": [x["path"] for x in fake.requests()],
    }
    save_capture("2.8-hooks-per-route", RESULTS)
    assert r.status_code < 500
