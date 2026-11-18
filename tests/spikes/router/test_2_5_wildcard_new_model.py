"""Spike 2.5: wildcard deployments (one per account) with the served model map route and cost a new model id
without restart.

Each account is one wildcard deployment `<prefix>/*` -> `openai/*` on the fake provider. A model id that exists
nowhere (not in the bundled map, no deployment of its own) is requested; then the served map gains an entry for it,
every replica reloads the map, and the same request is costed. Same Router object and same process throughout.
"""

import pytest
from mapgen import price, write_map
from routerlib import auth_keys, chat, poll, reload_map, uid

pytestmark = pytest.mark.spike

IN, OUT = 3e-06, 1.5e-05  # $ per token


def _cost(r):
    v = r.headers.get("x-litellm-response-cost")
    return None if v is None else float(v)


def test_wildcard_routes_and_costs_new_model_without_restart(master_key, litellm_admin, fake, spike, deployments):
    p = uid("kcw")
    a = deployments.add(f"{p}/*", f"{p}-acct-a", upstream="openai/*", api_key="key-acct-a")
    b = deployments.add(f"{p}/*", f"{p}-acct-b", upstream="openai/*", api_key="key-acct-b")
    new_id = f"kc-new-{uid('m')}"
    model = f"{p}/{new_id}"
    assert poll(lambda: chat(master_key, "b", model).status_code == 200, timeout=60)[0]

    # 1. routes at once, through the strategy, upstream model = the new id
    spike.prefer(b)
    fake.reset()
    before = {rep: chat(master_key, rep, model) for rep in "ab"}
    assert all(r.status_code == 200 for r in before.values())
    assert [q["body"]["model"] for q in fake.requests()] == [new_id, new_id]
    assert auth_keys(fake.requests()) == ["key-acct-b", "key-acct-b"]
    ev = spike.events(model=model)
    assert sorted(ev[-1]["candidates"]) == sorted([a, b])
    assert ev[-1]["candidate_models"] == [f"openai/{new_id}"] * 2
    routers = {rep: spike.events(model=model, replica=rep)[-1]["router_id"] for rep in "ab"}
    costs_before = {rep: _cost(r) for rep, r in before.items()}
    print(f"\n2.5 unknown id {new_id}: routed via {ev[-1]['chosen']}, cost header before map entry: {costs_before}")

    # 2. served map gains the model, every replica reloads, no restart
    write_map({new_id: price(IN, OUT)}, version=f"with-{new_id}")
    for rep in "ab":
        reload_map(litellm_admin, rep)
    after = {rep: chat(master_key, rep, model) for rep in "ab"}
    for rep, r in after.items():
        u = r.json()["usage"]
        expected = u["prompt_tokens"] * IN + u["completion_tokens"] * OUT
        print(f"    after reload {rep}: cost={_cost(r)} expected={expected}")
        assert _cost(r) == pytest.approx(expected)
    assert {rep: spike.events(model=model, replica=rep)[-1]["router_id"] for rep in "ab"} == routers

    # 3. the per-account allow-list is KeyConnect's: the strategy can refuse an id for one account
    spike.prefer(a)
    fake.reset()
    assert chat(master_key, "a", model).status_code == 200
    assert auth_keys(fake.requests()) == ["key-acct-a"]


def test_request_for_model_without_any_deployment(master_key, spike, deployments):
    """Observed: with no deployment at all, a bare id is refused by the proxy with 400 before routing. Once any wildcard
    deployment exists, every bare id (known to the map or not) passes the proxy and reaches the custom strategy with
    an EMPTY candidate list; what the strategy raises is what the client gets (the spike raises ValueError -> 500)."""
    unknown = f"nowhere-{uid('m')}"
    alone = {m: chat(master_key, "a", m).status_code for m in (unknown, "gpt-4o-mini")}
    assert spike.events() == []
    p = uid("kcw")
    deployments.add(f"{p}/*", f"{p}-acct-a", upstream="openai/*", api_key="key-acct-a")
    with_wc = {m: chat(master_key, "a", m).status_code for m in (unknown, "gpt-4o-mini")}
    ev = spike.events(model="gpt-4o-mini")
    print(
        f"\n2.5 no deployment: without wildcard {alone}; with {p}/* -> openai/*: {with_wc}; "
        f"strategy candidates for gpt-4o-mini={ev[-1]['candidates'] if ev else None}"
    )
    assert alone == {unknown: 400, "gpt-4o-mini": 400}
    assert with_wc == {unknown: 500, "gpt-4o-mini": 500}
    assert ev and ev[-1]["candidates"] == []
    assert spike.events(model=unknown)[-1]["candidates"] == []
