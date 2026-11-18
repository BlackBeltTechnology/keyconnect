"""Spike 2.2: LiteLLM re-invokes the strategy on retry with the failed deployment excluded (fake 500).

The spike config runs `num_retries: 1` (tests/spikes/router/spike-config.yaml). Account A's upstream model answers
500 (fake provider rule); the strategy prefers A. We record what the strategy sees on each call.
"""

import httpx
import pytest
from kcstack import LITELLM
from routerlib import auth_keys, uid

pytestmark = pytest.mark.spike


def _two_accounts(deployments, group):
    a = deployments.add(group, f"{group}-acct-a", upstream=f"openai/{group}-a", api_key="key-acct-a")
    b = deployments.add(group, f"{group}-acct-b", upstream=f"openai/{group}-b", api_key="key-acct-b")
    return a, b


def _send(master_key, group, stream=False):
    body = {"model": group, "messages": [{"role": "user", "content": "hi"}], "stream": stream}
    with httpx.Client(base_url=LITELLM["a"], headers={"Authorization": f"Bearer {master_key}"}, timeout=60) as http:
        with http.stream("POST", "/v1/chat/completions", json=body) as r:
            r.read()
            return r.status_code, r.text, dict(r.headers)


@pytest.mark.parametrize("stream", [False, True])
def test_retry_reinvokes_strategy_and_exposes_failed_deployment(stream, master_key, fake, spike, deployments):
    group = uid("kc22")
    a, b = _two_accounts(deployments, group)
    spike.prefer(a, b)
    spike.honour_exclusions(True)
    fake.set(f"{group}-a", status=500, times=1)

    status, text, headers = _send(master_key, group, stream)
    ev = spike.events(model=group)
    print(f"\n2.2 stream={stream} status={status} attempted_retries={headers.get('x-litellm-attempted-retries')}")
    for e in ev:
        print("   ", {k: e[k] for k in ("call_id", "candidates", "previous_ids", "retry_skipped", "chosen")})

    assert status == 200, text
    assert auth_keys(fake.requests()) == ["key-acct-a", "key-acct-b"]
    assert len(ev) == 2, "strategy must be called once per attempt"
    first, retry = ev
    assert first["call_id"] == retry["call_id"]
    assert first["previous_ids"] == [] and retry["previous_ids"] == [a]  # failed id reaches the strategy
    # ...but LiteLLM itself does NOT exclude it for a retryable status (500): still a candidate, not in the skip list
    assert sorted(retry["candidates"]) == sorted([a, b])
    assert retry["retry_skipped"] == []
    assert retry["chosen"] == b


def test_without_strategy_exclusion_the_retry_hits_the_failed_account(master_key, fake, spike, deployments):
    group = uid("kc22n")
    a, _b = _two_accounts(deployments, group)
    spike.prefer(a)
    spike.honour_exclusions(False)
    fake.set(f"{group}-a", status=500, times=2)

    status, _, _ = _send(master_key, group)
    ev = spike.events(model=group)
    assert [e["chosen"] for e in ev] == [a, a]
    assert auth_keys(fake.requests()) == ["key-acct-a", "key-acct-a"]
    assert status == 500
    print(f"\n2.2 no-exclusion: status={status}, chosen={[e['chosen'] for e in ev]}")


# observed on the pinned image: retryable statuses (should_retry: 408/409/429/5xx) are retried WITHOUT the failed id in
# `_retry_skipped_deployment_ids`; other statuses that still pass should_retry_this_error (401, 403) are retried
# WITH it; 400 and 404 are not retried. status -> (attempts, skip list LiteLLM hands the retry)
EXPECTED = {
    500: (2, []),
    503: (2, []),
    429: (2, []),
    408: (2, []),
    401: (2, ["acct-a"]),
    403: (2, ["acct-a"]),
    404: (1, None),
    400: (1, None),
}


@pytest.mark.parametrize("upstream_status", list(EXPECTED))
def test_litellm_skip_list_by_status(upstream_status, master_key, fake, spike, deployments):
    group = uid("kc22x")
    a, b = _two_accounts(deployments, group)
    spike.prefer(a, b)
    spike.honour_exclusions(False)  # the strategy ignores exclusions: shows what LiteLLM alone does
    fake.set(f"{group}-a", status=upstream_status, times=1)

    status, _, _ = _send(master_key, group)
    ev = spike.events(model=group)
    attempts = [
        (e["chosen"].removeprefix(f"{group}-"), [i.removeprefix(f"{group}-") for i in e["retry_skipped"]]) for e in ev
    ]
    print(f"\n2.2 upstream {upstream_status}: client status={status}, attempts={attempts}")
    n, skip = EXPECTED[upstream_status]
    assert len(ev) == n
    if n == 2:
        assert attempts[1][1] == skip
        # LiteLLM leaves the candidate list to the strategy: the failed deployment is still offered
        assert sorted(ev[1]["candidates"]) == sorted([a, b])
