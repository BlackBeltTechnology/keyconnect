"""Spike 2.1: the pinned router core honours a Python CustomRoutingStrategyBase installed with
router.set_custom_routing_strategy (two-account test)."""

import httpx
import pytest
from kcstack import LITELLM
from routerlib import auth_keys, poll, uid

pytestmark = pytest.mark.spike

BODIES = {
    "/v1/chat/completions": lambda m: {"model": m, "messages": [{"role": "user", "content": "hi"}]},
    "/v1/responses": lambda m: {"model": m, "input": "hi", "store": False},
    "/v1/messages": lambda m: {"model": m, "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]},
}


@pytest.mark.parametrize("path", list(BODIES))
@pytest.mark.parametrize("replica", ["a", "b"])
def test_strategy_chooses_the_account(path, replica, master_key, fake, spike, deployments):
    group = uid("kc21")
    acct_a = deployments.add(group, f"{group}-acct-a", upstream=f"openai/{group}", api_key="key-acct-a")
    acct_b = deployments.add(group, f"{group}-acct-b", upstream=f"openai/{group}", api_key="key-acct-b")
    http = httpx.Client(base_url=LITELLM[replica], headers={"Authorization": f"Bearer {master_key}"}, timeout=30)

    def send(n: int) -> list[str]:
        fake.reset()
        for _ in range(n):
            r = http.post(path, json=BODIES[path](group))
            assert r.status_code == 200, r.text
        return auth_keys(fake.requests())

    # replica B learns the deployments from the DB (config sync); wait until it serves the group
    assert poll(lambda: http.post(path, json=BODIES[path](group)).status_code == 200, timeout=60)[0]

    spike.prefer(acct_b)
    assert send(6) == ["key-acct-b"] * 6  # simple-shuffle would split ~50/50
    spike.prefer(acct_a)
    assert send(6) == ["key-acct-a"] * 6

    ev = spike.events(model=group, replica=replica)
    assert ev, "strategy never called"
    assert {e["core_type"] for e in ev} == {"PythonCore"}
    assert sorted(ev[-1]["candidates"]) == sorted([acct_a, acct_b])
    assert [e["chosen"] for e in ev[-6:]] == [acct_a] * 6
    installs = spike.installs(replica=replica)
    assert installs and installs[-1]["was_installed"] is True
    print(f"\n2.1 {replica} {path}: {len(ev)} strategy calls, core={ev[-1]['core_type']}, installs={len(installs)}")


# /v1/messages streaming to an openai/* deployment is bridged to upstream /v1/responses, whose stream the fake
# provider does not shape fully ('GenericEvent' object has no attribute 'type'); not a routing question.
@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/responses"])
def test_strategy_chooses_the_account_streaming(path, master_key, fake, spike, deployments):
    group = uid("kc21s")
    acct_a = deployments.add(group, f"{group}-acct-a", upstream=f"openai/{group}", api_key="key-acct-a")
    deployments.add(group, f"{group}-acct-b", upstream=f"openai/{group}", api_key="key-acct-b")
    spike.prefer(acct_a)
    fake.reset()
    with httpx.Client(base_url=LITELLM["a"], headers={"Authorization": f"Bearer {master_key}"}, timeout=30) as http:
        for _ in range(4):
            with http.stream("POST", path, json={**BODIES[path](group), "stream": True}) as r:
                assert r.status_code == 200
                r.read()
    assert auth_keys(fake.requests()) == ["key-acct-a"] * 4
    assert [e["chosen"] for e in spike.events(model=group)] == [acct_a] * 4
