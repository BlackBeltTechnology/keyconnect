"""Conformance (protocol-conformance "Key management contract tests"): a key blocked or unblocked through the
management API on replica A takes effect on replica B within 60 s (LiteLLM key cache), on every LiteLLM bump."""

import time

import httpx
from kcstack import LITELLM

LIMIT_S = 60


def status_on_b(key: str, model: str) -> int:
    return httpx.post(
        f"{LITELLM['b']}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}]},
        timeout=60,
    ).status_code


def seconds_until(pred, limit: float = LIMIT_S + 5) -> float:
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        if pred():
            return time.monotonic() - t0
        time.sleep(2)
    return float("inf")


def test_block_and_unblock_reach_the_second_replica_within_60_s(kc, fake):
    # 4.24 (E189)
    ben = kc.user("ben", "platform")
    kc.account("A", kc.id("ana"), "platform")
    key = kc.key(ben)
    assert seconds_until(lambda: status_on_b(key, kc.model) == 200) < LIMIT_S  # B knows the deployment and key
    kc.admin.post("/key/block", json={"key": key}).raise_for_status()
    blocked_after = seconds_until(lambda: status_on_b(key, kc.model) in (401, 403))
    assert blocked_after <= LIMIT_S, "blocked key still accepted on replica B after 60 s"
    kc.admin.post("/key/unblock", json={"key": key}).raise_for_status()
    accepted_after = seconds_until(lambda: status_on_b(key, kc.model) == 200)
    assert accepted_after <= LIMIT_S, "unblocked key still rejected on replica B after 60 s"
