"""Family deployments for the faux round-trip suite, all aimed at the fake provider (no real model is ever called).

Each family gets its own model group (one `KcWorld`), a caller (ben), his key and two accounts he owns (own lane: the
sharing gate's spare-capacity pacing stays out of a protocol test; a 429/529 on one fails over to the other).
Deployments are written as the provider definitions write them (see test_families.py) with
`model_info.supports_reasoning` so LiteLLM accepts pi's reasoning parameters for the fake's model ids."""

import urllib.parse
from dataclasses import dataclass, field

import httpx
from kcfixtures import KcWorld
from kcstack import LITELLM, wait_until

FAKE_HOST = "fake-provider:9000"
FAKE_ROOT = f"http://{FAKE_HOST}"

# family -> (provider, catalog family, litellm_params, upstream wire). `{aid}` is the account id.
FAMILIES: dict[str, tuple[str, str, dict, str]] = {
    "claude": ("anthropic", "anthropic", {"model": "anthropic/{aid}", "api_base": FAKE_ROOT}, "anthropic"),
    "openai": ("openai", "openai", {"model": "openai/{aid}", "api_base": f"{FAKE_ROOT}/v1"}, "responses"),
    "gemini": (
        "gemini",
        "google",
        {
            "model": "kc_gemini_code_assist/{aid}",
            "custom_llm_provider": "kc_gemini_code_assist",
            "api_base": FAKE_ROOT,
            "api_key": "ya29.fake",
            "extra_body": {"project": "proj-kc"},
        },
        "gemini",
    ),
    "glm": ("zai", "zai", {"model": "anthropic/{aid}", "api_base": FAKE_ROOT}, "anthropic"),
    "kimi": ("kimi", "moonshot", {"model": "openai/{aid}", "api_base": f"{FAKE_ROOT}/v1"}, "responses"),
    "deepseek": ("deepseek", "deepseek", {"model": "deepseek/{aid}", "api_base": f"{FAKE_ROOT}/v1"}, "chat"),
}


def check_target(deployment: dict, where: str = "") -> None:
    """Fails naming the deployment when its `api_base` is not the fake provider (X502)."""
    host = urllib.parse.urlsplit(deployment.get("api_base") or "").netloc
    assert host == FAKE_HOST, f"{where}deployment aimed at {host or 'no api_base'}, not {FAKE_HOST}: {deployment}"


@dataclass
class Family:
    name: str
    wire: str
    world: KcWorld
    key: str
    accounts: list[str] = field(default_factory=list)
    deployments: list[dict] = field(default_factory=list)

    @property
    def model(self) -> str:
        return self.world.model


def _reasoning_on(replica: str, admin: httpx.Client, dep: str) -> bool:
    r = httpx.get(f"{replica}/model/info", headers=dict(admin.headers), params={"litellm_model_id": dep}, timeout=10)
    data = (r.json().get("data") or []) if r.status_code == 200 else []
    return any((d.get("model_info") or {}).get("supports_reasoning") is True for d in data)


def build(admin: httpx.Client, name: str) -> Family:
    provider, family, params, wire = FAMILIES[name]
    world = KcWorld(admin)
    ben = world.user("ben", "platform")
    fam = Family(name, wire, world, world.key(ben))
    for acct in ("A", "B"):
        p = {"api_key": "fake", **params}
        aid = world.account(acct, ben, "platform", litellm_params=p, provider=provider, family=family)
        dep = f"dep-{aid}"
        deployed = {**p, "model": p["model"].format(aid=aid)}
        check_target(deployed)  # user rule: no real model calls; anything but the fake stops the suite here
        admin.post("/model/delete", json={"id": dep}).raise_for_status()
        info = {"id": dep, "supports_reasoning": True}
        admin.post(
            "/model/new", json={"model_name": world.model, "litellm_params": deployed, "model_info": info}
        ).raise_for_status()
        fam.accounts.append(aid)
        fam.deployments.append(deployed)
    deps = [f"dep-{a}" for a in fam.accounts]
    assert wait_until(
        lambda: all(_reasoning_on(r, admin, d) for r in LITELLM.values() for d in deps), timeout=90, interval=1
    ), f"{name}: deployments not on every replica"
    return fam
