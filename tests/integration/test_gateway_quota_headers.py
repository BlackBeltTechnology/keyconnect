"""L2: passive quota (quota "Window snapshots from headers and usage endpoints", 7.1 gateway half): a successful
answer's rate-limit headers update the account's window snapshot in redis-kc and emit a `window` signal."""

import time

import httpx
import pytest
from kcstack import LITELLM, wait_until

URL = LITELLM["a"]


@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/messages"])
def test_headers_of_a_success_update_the_window(kc, fake, path):
    ben = kc.user("ben", "platform")
    params = {"model": "anthropic/{aid}", "api_base": "http://fake-provider:9000", "api_key": "fake"}
    a = kc.account(
        "C", kc.id("ana"), "platform", used_pct=10.0, quota_headers="anthropic_unified", litellm_params=params
    )
    reset_s = int(time.time()) + 4 * 3600
    fake.set(
        a,
        headers={
            "anthropic-ratelimit-unified-5h-utilization": "0.37",
            "anthropic-ratelimit-unified-5h-reset": str(reset_s),
        },
    )
    since = int(time.time() * 1000) - 1000
    body = {"model": kc.model, "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]}
    r = httpx.post(
        f"{URL}{path}",
        headers={"Authorization": f"Bearer {kc.key(ben)}", "anthropic-version": "2023-06-01"},
        json=body,
        timeout=60,
    )
    assert r.status_code == 200, r.text
    assert wait_until(lambda: float(kc.r.hget(f"kc:win:{a}:5h", "used_pct")) == 37.0, timeout=10, interval=0.2)
    w = kc.r.hgetall(f"kc:win:{a}:5h")
    assert (int(w["reset_ms"]), w["source"]) == (reset_s * 1000, "header")
    sigs = [f for _, f in kc.r.xrange("kc:stream:signals", min=f"{since}-0") if f.get("account_id") == a]
    assert [(s["kind"], s["window"]) for s in sigs if s["kind"] == "window"] == [("window", "5h")]
