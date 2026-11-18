"""Spike 2.3: which management calls replace the Router object, what /model/update resets, and how long a change
takes to reach the second replica (measured).

Router identity = id(proxy_server.llm_router) recorded by the spike strategy on each routed request; "strategy still
installed" = the plugin's per-request install check found its selector still bound on the router core.
"""

import statistics
import time

import pytest
from routerlib import auth_keys, chat, poll, uid

pytestmark = pytest.mark.spike


def _route(master_key, spike, replica, group):
    """One request on `replica`; returns (router_id, registry_version, was_installed) seen for it."""
    r = chat(master_key, replica, group)
    assert r.status_code == 200, r.text
    ev = spike.events(model=group, replica=replica)[-1]
    inst = spike.installs(replica=replica)[-1]
    return ev["router_id"], ev["registry_version"], inst["was_installed"]


def test_model_management_calls_keep_router_and_strategy(master_key, litellm_admin, fake, spike, deployments):
    group = uid("kc23")
    acct = deployments.add(group, f"{group}-acct", upstream=f"openai/{group}", api_key="key-1")
    poll(lambda: chat(master_key, "b", group).status_code == 200, timeout=60)
    before = {r: _route(master_key, spike, r, group) for r in "ab"}
    assert all(v[2] for v in before.values()), before  # installed

    calls = {
        "model/new other": lambda: deployments.add(uid("kc23o"), uid("kc23o-id"), upstream="openai/x", api_key="k"),
        "model/update same": lambda: litellm_admin["a"].post(
            "/model/update", json={"model_info": {"id": acct}, "litellm_params": {"api_key": "key-1"}}
        ),
        "model/update api_key": lambda: litellm_admin["a"].post(
            "/model/update", json={"model_info": {"id": acct}, "litellm_params": {"api_key": "key-2"}}
        ),
        "model/update model_info": lambda: litellm_admin["a"].post(
            "/model/update", json={"model_info": {"id": acct, "kc_models": ["m1", "m2"]}, "litellm_params": {}}
        ),
        "model/delete other": lambda: litellm_admin["a"].post("/model/delete", json={"id": deployments.ids[1]}),
    }
    rows = []
    prev = before
    for name, call in calls.items():
        r = call()
        assert getattr(r, "status_code", 200) == 200, getattr(r, "text", r)
        time.sleep(1.5)  # let replica B apply it (config sync); measured separately below
        after = {rep: _route(master_key, spike, rep, group) for rep in "ab"}
        rows.append(
            (
                name,
                {rep: (after[rep][0] == before[rep][0], after[rep][1] - prev[rep][1], after[rep][2]) for rep in "ab"},
            )
        )
        prev = after
    print("\n2.3 call -> replica: (same Router object, registry version delta, strategy still installed)")
    for name, row in rows:
        print(f"    {name:24s} {row}")
    for _name, row in rows:
        for rep in "ab":
            assert row[rep][0] is True and row[rep][2] is True
    by = dict(rows)
    assert by["model/update same"]["a"][1] == 0  # identical params: no-op upsert
    assert by["model/update api_key"]["a"][1] > 0  # changed params: pop + re-add of the deployment
    fake.reset()
    for rep in "ab":
        chat(master_key, rep, group)
    assert auth_keys(fake.requests()) == ["key-2", "key-2"]


def _timed(n, setup, act, done):
    out = []
    for _ in range(n):
        ctx = setup()
        t0 = time.monotonic()
        act(ctx)
        ok, _ = poll(lambda ctx=ctx: done(ctx), timeout=90, interval=0.05)
        assert ok, "never propagated"
        out.append(time.monotonic() - t0)
    return out


def test_propagation_time_to_second_replica(master_key, litellm_admin, fake, spike, deployments):
    n = 5

    def new_setup():
        return uid("kc23p")

    def new_act(group):
        deployments.add(group, f"{group}-id", upstream=f"openai/{group}", api_key="key-1")

    def b_serves(group):
        return chat(master_key, "b", group).status_code == 200

    t_new = _timed(n, new_setup, new_act, b_serves)

    def upd_setup():
        group = uid("kc23u")
        new_act(group)
        assert poll(lambda: b_serves(group), timeout=90)[0]
        return group

    def upd_act(group):
        r = litellm_admin["a"].post(
            "/model/update", json={"model_info": {"id": f"{group}-id"}, "litellm_params": {"api_key": "key-2"}}
        )
        assert r.status_code == 200, r.text

    def b_uses_new_key(group):
        fake.reset()
        chat(master_key, "b", group)
        return auth_keys(fake.requests()) == ["key-2"]

    t_upd = _timed(n, upd_setup, upd_act, b_uses_new_key)

    def del_act(group):
        assert litellm_admin["a"].post("/model/delete", json={"id": f"{group}-id"}).status_code == 200

    t_del = _timed(n, upd_setup, del_act, lambda g: not b_serves(g))

    print("\n2.3 propagation A -> B (s), poll every 50 ms incl. request time:")
    for name, ts in (("model/new", t_new), ("model/update", t_upd), ("model/delete", t_del)):
        print(f"    {name:13s} median={statistics.median(ts):.2f} max={max(ts):.2f} all={[round(t, 2) for t in ts]}")
    assert max(t_new + t_upd + t_del) < 60


def test_router_settings_change_resets_strategy_without_replacing_router(
    master_key, litellm_admin, fake, spike, deployments
):
    group = uid("kc23s")
    a = deployments.add(group, f"{group}-acct-a", upstream=f"openai/{group}", api_key="key-acct-a")
    deployments.add(group, f"{group}-acct-b", upstream=f"openai/{group}", api_key="key-acct-b")
    assert poll(lambda: chat(master_key, "b", group).status_code == 200, timeout=60)[0]
    spike.prefer(a)
    before = {r: _route(master_key, spike, r, group) for r in "ab"}
    spike.no_reinstall(True)
    try:
        r = litellm_admin["a"].post("/config/update", json={"router_settings": {"routing_strategy": "least-busy"}})
        assert r.status_code == 200, r.text

        def reset_on(rep):
            chat(master_key, rep, group)
            return spike.installs(replica=rep)[-1]["was_installed"] is False

        lost = {rep: poll(lambda rep=rep: reset_on(rep), timeout=90, interval=0.2) for rep in "ab"}
        print(f"\n2.3 routing_strategy change -> strategy lost: { {k: round(v[1], 2) for k, v in lost.items()} } s")
        assert all(v[0] for v in lost.values())
        # with the strategy gone LiteLLM routes by its own strategy: the spike strategy is no longer called
        calls = len(spike.events(model=group))
        fake.reset()
        for _ in range(12):
            assert chat(master_key, "a", group).status_code == 200
        keys = auth_keys(fake.requests())
        print(
            f"    without strategy (A): {keys.count('key-acct-a')} x acct-a, {keys.count('key-acct-b')} x acct-b,"
            f" strategy calls {len(spike.events(model=group)) - calls}"
        )
        assert len(spike.events(model=group)) == calls
        router_after = {rep: spike.installs(replica=rep)[-1]["router_id"] for rep in "ab"}
        assert router_after == {rep: before[rep][0] for rep in "ab"}  # same Router object
    finally:
        spike.no_reinstall(False)
        litellm_admin["a"].post("/config/update", json={"router_settings": {"routing_strategy": "simple-shuffle"}})
    # the per-request check re-installs it
    fake.reset()
    for rep in "ab":
        chat(master_key, rep, group)
    assert auth_keys(fake.requests()) == ["key-acct-a", "key-acct-a"]


def test_deleting_every_deployment_keeps_the_router(master_key, litellm_admin, spike, deployments):
    """Source: proxy_server.py _update_llm_router builds a Router only while llm_router is None; never on delete."""
    g1 = uid("kc23d")
    deployments.add(g1, f"{g1}-id", upstream=f"openai/{g1}", api_key="k")
    first = _route(master_key, spike, "a", g1)[0]
    rows = litellm_admin["a"].get("/model/info").json()["data"]
    for m in rows:
        litellm_admin["a"].post("/model/delete", json={"id": m["model_info"]["id"]})
    assert litellm_admin["a"].get("/model/info").json()["data"] == []
    g2 = uid("kc23d")
    deployments.add(g2, f"{g2}-id", upstream=f"openai/{g2}", api_key="k")
    second, _, installed = _route(master_key, spike, "a", g2)
    print(f"\n2.3 delete-all then add: same Router={first == second}, strategy still installed={installed}")
    assert first == second and installed
