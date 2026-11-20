"""L2 (quota "Unknown model price": 7.44, 7.50; gateway-runtime "New models usable within the hour": 3.51):
a routable model with no price in the served map is costed at the
highest-priced sibling of its provider family (else the highest price of any family), marked as an estimate, and
counted in the dollar limit of a `metered` account; the request is served. Expected prices are read from the served
map as LiteLLM loads it (a fresh interpreter in the LiteLLM container fetches `LITELLM_MODEL_COST_MAP_URL`).
"""

import json
import subprocess

import httpx
from kcfixtures import FAKE_INTERNAL
from kcstack import COMPOSE, LITELLM, PROXY, ROOT, wait_until
from keyconnect_plugin.events import REQUEST_STREAM

TOP = """
import json, sys, litellm
fam = sys.argv[1]
def priced(v):
    return isinstance(v, dict) and isinstance(v.get("input_cost_per_token"), (int, float))
priced = [v for v in litellm.model_cost.values() if priced(v)]
sib = [v for v in priced if fam and v.get("litellm_provider") == fam] or priced
top = max(sib, key=lambda v: float(v["input_cost_per_token"]))
print(json.dumps({"in": top["input_cost_per_token"], "out": top.get("output_cost_per_token") or 0}))
"""


def top_price(family: str) -> dict:
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "litellm", "/app/.venv/bin/python", "-c", TOP, family],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(p.stdout.strip().splitlines()[-1])


def metered(kc, name: str, model: str, provider: str) -> str:
    base = FAKE_INTERNAL.removesuffix("/v1") if provider == "anthropic" else FAKE_INTERNAL  # LiteLLM adds /v1/messages
    params = {"model": model, "api_base": base, "api_key": "fake"}
    return kc.account(
        name,
        kc.id("ana"),
        "platform",
        litellm_params=params,
        plan="metered",
        provider=provider,
        family=provider,
        weekly_budget_usd=100,
    )


def event_for(kc, user: str) -> dict:
    found: dict = {}

    def seen() -> bool:
        for _, f in kc.r.xrevrange(REQUEST_STREAM, count=200):
            if f.get("user_id") == user:
                found.update(f)
                return True
        return False

    assert wait_until(seen, 20, 0.5), "no request event"
    return found


def ask(kc, key: str) -> httpx.Response:
    body = {"model": kc.model, "max_tokens": 20, "messages": [{"role": "user", "content": "hi"}]}
    return httpx.post(
        f"{LITELLM['a']}/v1/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60
    )


def check_cost(ev: dict, price: dict) -> None:
    usage_in, usage_out = int(ev["input_tokens"]), int(ev["output_tokens"])
    assert usage_in + usage_out > 0, ev
    expected = usage_in * price["in"] + usage_out * price["out"]
    assert abs(float(ev["cost_list_usd"]) - expected) < 1e-9, (ev, price)
    assert ev["cost_estimate"] == "1", ev


def test_e272_e157_new_anthropic_model_costed_at_the_highest_priced_sibling(kc, fake):
    # 7.44: `anthropic/claude-new-x` is in no catalog; the Anthropic sibling with the highest price
    # 3.51 (E157): usable at once, cost at the highest Anthropic input price (not an OpenAI model's),
    # `/v1/models` context window unknown
    kc.model = f"anthropic/claude-new-x-{kc.tag}"
    ben = kc.user("ben", "platform")
    aid = metered(kc, "A", "anthropic/claude-new-x", "anthropic")
    key = kc.key(ben)
    r = ask(kc, key)
    assert r.status_code == 200, r.text
    price = top_price("anthropic")
    # the served map's priciest Anthropic entry (its data, not a fixed Opus price: the map lists only served models)
    assert price["in"] > 0 and price["out"] > 0, price
    assert price["in"] < top_price("")["in"], price  # a pricier model of another family is not used
    m = httpx.get(f"{PROXY}/v1/models/{kc.model}", headers={"Authorization": f"Bearer {key}"}, timeout=10)
    assert m.status_code == 200 and m.json()["context_window"] is None, m.text
    ev = event_for(kc, ben)
    assert ev["account_id"] == aid, ev
    check_cost(ev, price)
    assert kc.r.zcard(f"kc:spend:{aid}") == 1  # counted in the metered account's rolling spend (dollar limit)


def test_e2011_family_without_a_priced_model_uses_the_highest_price_of_any_family(kc, fake):
    # 7.50: a model group with no provider family known to the map: highest price across all families; served
    ben = kc.user("ben", "platform")
    aid = metered(kc, "A", "openai/{aid}", "openai")
    r = ask(kc, kc.key(ben))
    assert r.status_code == 200, r.text
    ev = event_for(kc, ben)
    assert ev["account_id"] == aid, ev
    check_cost(ev, top_price(""))
    assert kc.r.zcard(f"kc:spend:{aid}") == 1
