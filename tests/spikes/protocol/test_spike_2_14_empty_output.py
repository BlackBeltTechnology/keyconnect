"""Spike 2.14: an upstream 200 with no output items. What LiteLLM 1.109.1 passes to the client today (guard off),
and what a plugin output guard can turn it into (probe guard modes: "event" = the dialect's own error event,
"raise" = raise HTTPException in the hook). Captures: tests/spikes/protocol/captures/2.14-empty-output.json.
"""

import time

import pytest
from kcspike import TARGETS, call, empty_json, empty_sse, summarise_ok, upstream_dialect

pytestmark = pytest.mark.spike

MATRIX = [
    (route, target, stream)
    for route in ("responses", "messages", "chat")
    for target in TARGETS
    for stream in (False, True)
]
RESULTS: dict = {}


def _client_view(route: str, stream: bool, resp: dict) -> dict:
    if resp["status"] != 200:
        return {"status": resp["status"], "headers": resp["headers"], "body": resp.get("json") or resp["text"][:300]}
    if stream:
        return {
            "status": 200,
            "events": resp.get("events"),
            "transport_error": resp.get("transport_error"),
            "tail": resp["text"][-300:],
        }
    return {"status": 200, **summarise_ok(route, resp)}


def _is_error(route: str, stream: bool, view: dict) -> bool:
    if view["status"] != 200:
        return True
    if stream:
        ev = view["events"] or []
        if view.get("transport_error"):
            return False  # a cut stream is not a dialect error the client can act on
        return any(e == "response.failed" or e.startswith("error") for e in ev) and not any(
            e in ("response.completed", "message_stop") for e in ev
        )
    if route == "responses":
        return view.get("resp_status") == "failed"
    return False


@pytest.mark.parametrize(
    ("route", "target", "stream"), MATRIX, ids=[f"{r}-{t}-{'stream' if s else 'json'}" for r, t, s in MATRIX]
)
def test_empty_output(route, target, stream, fake, probe, master_key, deploy, save_capture):
    dep = deploy(TARGETS[target][0])
    upstream_model = TARGETS[target][1]
    dialect = upstream_dialect(route, target)
    out = {}
    for mode in (False, "event", "raise", "proxyexc"):
        fake.reset()
        if stream:
            fake.set(upstream_model, sse=empty_sse(dialect, upstream_model))
        else:
            fake.set(upstream_model, body=empty_json(dialect, upstream_model))
        probe.reset()
        probe.guard(mode)
        resp = call(master_key, route, dep, stream)
        time.sleep(0.8)
        view = _client_view(route, stream, resp)
        out[str(mode or "off")] = {
            "client": view,
            "client_sees_error": _is_error(route, stream, view),
            "upstream_path": (fake.requests() or [{}])[-1].get("path"),
            "hooks": probe.hooks(),
            "guard": [e for e in probe.events() if e["hook"] in ("streaming_iterator_guard", "post_call_success")],
            "log": [
                {k: e.get(k) for k in ("hook", "status", "resp", "exc")}
                for e in probe.events()
                if e["hook"].startswith(("log_", "post_call_failure"))
            ],
        }
    RESULTS[f"{route}-{target}-{'stream' if stream else 'json'}"] = out
    save_capture("2.14-empty-output", RESULTS)
    assert out["event"]["client_sees_error"], out["event"]
    assert out["proxyexc"]["client_sees_error"], out["proxyexc"]
