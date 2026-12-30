# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""Every LiteLLM provider is connectable (test-plan E5009, task 6.65), accounts overlay (`accounts_compose.yaml`).

The generated `custom_openai` definition (from the pinned LiteLLM's provider list, written by `model-map-init`) is
connected with its fields at the fake provider (`connect.allowedBaseHosts: [fake-provider]` in the api's config file
and mirrored to redis-kc for the strategy), its models come from the entered endpoint's `/models`, and a request is
routed to the fake provider. No real provider is called.
"""

import subprocess
import uuid

import httpx
import pytest
from kcstack import COMPOSE, LITELLM, ROOT
from test_accounts_logins import _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_routing import keys  # noqa: F401  (fixture)
from test_websec_bff import user  # noqa: F401  (fixture)

FREE = {"input_price_per_1m": "0", "output_price_per_1m": "0"}
BASE = "http://fake-provider:9000/v1"
MIRROR = """
import asyncio
from keyconnect_api import settings
from keyconnect_api.accounts import connect_form
from keyconnect_plugin.ledger import client

async def main():
    cfg = settings.load()
    hosts = connect_form.allowed_base_hosts(cfg.config_file)
    r = client.connect(cfg.redis_url)
    await connect_form.mirror_base_hosts(r, cfg.config_file)
    await r.aclose()
    print(",".join(hosts) or "-")
asyncio.run(main())
"""


def _config(text: str) -> None:
    cmd = "mkdir -p /etc/keyconnect && cat > /etc/keyconnect/config.yaml"
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "-u", "0", "keyconnect-api", "sh", "-c", cmd],
        input=text,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr


@pytest.fixture
def allowed():
    _config("connect:\n  allowedBaseHosts: [fake-provider]\n")
    assert _py(MIRROR) == "fake-provider"
    yield
    _config("{}\n")
    assert _py(MIRROR) == "-"


def test_generated_provider_connects_and_routes(ben, fake, keys, allowed):
    providers = {p["id"]: p for p in ben.get("/api/app/providers").json()}
    assert len(providers) > 100
    p = providers["custom_openai"]
    assert p["generated"] and p["needs_base_url"] and not p["straightforward"]
    assert [f["name"] for f in p["fields"]][:1] == ["api_base"]

    bad = ben.post(
        "/api/app/accounts",
        json={"provider_id": "custom_openai", "fields": {"api_base": "http://redis-kc:6379"}, "weekly_budget_usd": 10},
    )
    assert bad.status_code == 400 and "can't be used" in bad.text

    secret = f"fake-key-{uuid.uuid4().hex[:8]}"
    r = ben.post(
        "/api/app/accounts",
        json={
            "provider_id": "custom_openai",
            "fields": {"api_base": BASE, "api_key": secret, **FREE},
            "weekly_budget_usd": 10,
        },
    )
    assert r.status_code == 201, r.text
    assert secret not in r.text
    account = r.json()["id"]
    assert any(q["path"] == "/v1/models" for q in fake.requests(models=True))  # models from the entered endpoint
    try:
        key = keys(ben.uid)
        sent = httpx.post(
            f"{LITELLM['a']}/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": "custom_openai/fake-chat", "messages": [{"role": "user", "content": "hi"}]},
            timeout=60,
        )
        assert sent.status_code == 200, sent.text
        chats = [q for q in fake.requests() if q["path"] == "/v1/chat/completions"]
        assert chats and chats[-1]["body"]["model"] == "fake-chat"
        assert chats[-1]["headers"].get("authorization") == f"Bearer {secret}"
    finally:
        assert ben.delete(f"/api/app/accounts/{account}").status_code == 204
