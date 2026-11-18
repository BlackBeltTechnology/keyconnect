"""Spike 2.9: what the failure hooks see for upstream provider errors versus LiteLLM's own rejections (key limits,
param validation, unknown model, auth) and KeyConnect refusals (pre-call HTTPException with x-keyconnect-origin).
Capture: tests/spikes/protocol/captures/2.9-failure-origin.json.
"""

import concurrent.futures
import time
import uuid

import pytest
from kcspike import TARGETS, call
from kcstack import FAKE_INTERNAL

pytestmark = pytest.mark.spike

RESULTS: dict = {}
FAILURE_HOOKS = ("post_call_failure", "post_call_failure_deployment", "log_failure")


def _record(name, probe, resp, save_capture, **extra):
    time.sleep(1.0)
    ev = probe.events()
    RESULTS[name] = {
        "client": {
            "status": resp["status"],
            "headers": resp["headers"],
            "body": (resp.get("json") or resp["text"][:300]),
        },
        "hooks": [e["hook"] for e in ev],
        "failure": {
            e["hook"]: {k: e.get(k) for k in ("exc", "deployment", "error_information", "status", "route")}
            for e in ev
            if e["hook"] in FAILURE_HOOKS
        },
        **extra,
    }
    save_capture("2.9-failure-origin", RESULTS)
    return RESULTS[name]


@pytest.fixture
def key_with(litellm_admin):
    made = []

    def make(**limits) -> str:
        r = litellm_admin["a"].post("/key/generate", json={"key_alias": f"spk-{uuid.uuid4().hex[:6]}", **limits})
        r.raise_for_status()
        made.append(r.json()["key"])
        return made[-1]

    yield make
    if made:
        litellm_admin["a"].post("/key/delete", json={"keys": made})


PROVIDER = [
    ("provider-429-chat-openai", "chat", "openai", False, 429, {"retry-after": "7"}),
    ("provider-500-chat-openai", "chat", "openai", False, 500, {}),
    ("provider-401-chat-openai", "chat", "openai", False, 401, {}),
    ("provider-429-responses-openai-stream", "responses", "openai", True, 429, {"retry-after": "7"}),
    ("provider-429-responses-anthropic", "responses", "anthropic", False, 429, {"retry-after": "7"}),
    ("provider-429-messages-anthropic", "messages", "anthropic", False, 429, {"retry-after": "7"}),
    ("provider-529-messages-anthropic", "messages", "anthropic", False, 529, {"retry-after": "9"}),
    (
        "provider-429-chat-anthropic",
        "chat",
        "anthropic",
        False,
        429,
        {"retry-after": "7", "anthropic-ratelimit-unified-reset": "1763400000"},
    ),
    ("provider-529-messages-anthropic-stream", "messages", "anthropic", True, 529, {}),
]


@pytest.mark.parametrize(
    ("name", "route", "target", "stream", "status", "headers"), PROVIDER, ids=[p[0] for p in PROVIDER]
)
def test_provider_error(name, route, target, stream, status, headers, fake, probe, master_key, deploy, save_capture):
    dep = deploy(TARGETS[target][0])
    fake.set(TARGETS[target][1], status=status, headers=headers)
    probe.reset()
    resp = call(master_key, route, dep, stream)
    rec = _record(name, probe, resp, save_capture, upstream_calls=len(fake.requests()))
    assert resp["status"] >= 400 or "error" in resp["text"]
    assert "post_call_failure" in rec["hooks"]


@pytest.mark.parametrize("exc", ["HTTPException", "ProxyException"])
def test_keyconnect_refusal(exc, fake, probe, master_key, litellm_admin, save_capture):
    prefix = {"HTTPException": "kc-refuse", "ProxyException": "kc-refpx"}[exc]
    name = f"{prefix}-{uuid.uuid4().hex[:6]}"
    litellm_admin["a"].post(
        "/model/new",
        json={
            "model_name": name,
            "litellm_params": {"model": "openai/gpt-5.1", "api_base": FAKE_INTERNAL, "api_key": "fake"},
            "model_info": {"id": name},
        },
    ).raise_for_status()
    try:
        out = {}
        for route in ("chat", "responses", "messages"):
            for stream in (False, True):
                probe.reset()
                resp = call(master_key, route, name, stream)
                out[f"{route}-{'stream' if stream else 'json'}"] = _record(
                    f"kc-refusal-{exc}-{route}-{'stream' if stream else 'json'}",
                    probe,
                    resp,
                    save_capture,
                    upstream_calls=len(fake.requests()),
                )
        assert all(v["client"]["status"] == 429 for v in out.values()), {k: v["client"] for k, v in out.items()}
    finally:
        litellm_admin["a"].post("/model/delete", json={"id": name})


def test_litellm_rpm_limit(fake, probe, master_key, deploy, key_with, save_capture):
    dep = deploy("openai/gpt-5.1")
    key = key_with(rpm_limit=1)
    call(master_key, "chat", dep, False, key=key)
    probe.reset()
    resp = call(master_key, "chat", dep, False, key=key)
    rec = _record("litellm-rpm-limit", probe, resp, save_capture)
    assert resp["status"] == 429, resp
    assert rec["hooks"]


def test_litellm_parallel_limit(fake, probe, master_key, deploy, key_with, save_capture):
    dep = deploy("openai/gpt-5.1")
    key = key_with(max_parallel_requests=1)
    fake.set("gpt-5.1", delay_ms=2500)
    probe.reset()
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        first = ex.submit(call, master_key, "chat", dep, False, None, key)
        time.sleep(0.6)
        second = ex.submit(call, master_key, "chat", dep, False, None, key)
        results = [first.result(), second.result()]
    bad = [r for r in results if r["status"] != 200]
    rec = _record(
        "litellm-parallel-limit",
        probe,
        bad[0] if bad else results[1],
        save_capture,
        statuses=[r["status"] for r in results],
    )
    assert bad and bad[0]["status"] == 429, [r["status"] for r in results]
    assert rec


def test_litellm_unsupported_param(fake, probe, master_key, deploy, save_capture):
    dep = deploy("anthropic/claude-sonnet-4-5")
    probe.reset()
    resp = call(master_key, "chat", dep, False, extra={"store": False})
    _record("litellm-unsupported-param", probe, resp, save_capture, upstream_calls=len(fake.requests()))
    assert resp["status"] == 400 and not fake.requests()


def test_litellm_unknown_model_and_bad_key(fake, probe, master_key, save_capture):
    probe.reset()
    resp = call(master_key, "chat", "no-such-model-spike", False)
    _record("litellm-unknown-model", probe, resp, save_capture)
    probe.reset()
    resp2 = call(master_key, "chat", "no-such-model-spike", False, key="sk-wrong-spike")
    _record("litellm-bad-key", probe, resp2, save_capture)
    assert resp["status"] >= 400 and resp2["status"] == 401


@pytest.mark.parametrize("kind", ["timeout", "connect"])
def test_provider_transport_error(kind, fake, probe, master_key, litellm_admin, save_capture):
    """No HTTP answer from the provider: deployment timeout, or nothing listening at api_base."""
    name = f"spk-{kind}-{uuid.uuid4().hex[:6]}"
    params = {"model": "openai/gpt-5.1", "api_key": "fake"}
    if kind == "timeout":
        params.update(api_base=FAKE_INTERNAL, timeout=1)
        fake.set("gpt-5.1", delay_ms=4000)
    else:
        params.update(api_base="http://fake-provider:9999/v1")
    litellm_admin["a"].post(
        "/model/new", json={"model_name": name, "litellm_params": params, "model_info": {"id": name}}
    ).raise_for_status()
    try:
        probe.reset()
        resp = call(master_key, "chat", name, False)
        rec = _record(f"provider-{kind}", probe, resp, save_capture)
        assert resp["status"] >= 400 and "post_call_failure" in rec["hooks"]
    finally:
        litellm_admin["a"].post("/model/delete", json={"id": name})
