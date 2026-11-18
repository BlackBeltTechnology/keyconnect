"""L2: sharing rules stored as one Keycloak group attribute bound the owners' limits (litellm-admin).
WP-sync, tasks 5.84, 5.13. The owner sets limits with the desktop route (`PUT /api/app/accounts/{id}/sharing`).
"""

import json
import subprocess
import uuid

import httpx
import pytest
from kcstack import COMPOSE, ROOT, wait_until
from keyconnect_api.identity.rules import DEFAULTS
from test_sharing_api import account, people
from test_sync_admin import RULES
from test_sync_events import admin_client, full_sync, new_group
from test_sync_keys import _py
from test_sync_tenancy import facts


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


FULL = "import asyncio; from keyconnect_api.identity import service; asyncio.run(service.get().full())"


def set_rules(kca, gid: str, rules: dict) -> None:
    g = kca.get(f"/groups/{gid}").json()
    g["attributes"] = {**(g.get("attributes") or {}), "keyconnect.sharing": [json.dumps(rules)]}
    kca.put(f"/groups/{gid}", json=g).raise_for_status()


def test_provider_highest_limit_bounds_only_that_provider(kca):
    """X142 (5.84): "platform" highestLimit 70, providerHighestLimit anthropic 50 -> Claude 55 refused (max 50),
    OpenAI 70 accepted."""
    gid = new_group(kca, "rules-platform")
    set_rules(kca, gid, {"highestLimit": 70, "providerHighestLimit": {"anthropic": 50}})
    full_sync()
    ana = people(kca, gid, "Ana")[0]
    claude, gpt = account(ana), account(ana, label="ChatGPT")
    facts("set", account=gpt, values={"provider_id": "chatgpt", "family": "openai"})

    def put(acct: str, pct: int) -> httpx.Response:
        return ana.req("PUT", f"/api/app/accounts/{acct}/sharing", json={"sharing_enabled": True, "limit_pct": pct})

    assert wait_until(lambda: put(gpt, 70).status_code == 200, timeout=10)
    r = put(claude, 55)
    assert r.status_code in (400, 409, 422) and "50" in r.text, r.text
    assert put(claude, 50).status_code == 200


def test_new_group_with_invalid_first_rules_uses_realm_defaults(kca):
    """E1011 (5.13): new group "labs" whose first `keyconnect.sharing` has highestLimit 73 -> realm defaults,
    error logged, operator alert."""
    name = f"labs-{uuid.uuid4().hex[:6]}"
    r = kca.post("/groups", json={"name": name, "attributes": {"keyconnect.sharing": ['{"highestLimit": 73}']}})
    r.raise_for_status()
    gid = r.headers["Location"].rsplit("/", 1)[1]
    p = subprocess.run([*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", FULL],
                       cwd=ROOT, capture_output=True, text=True, check=True)  # fmt: skip
    logs = subprocess.run([*COMPOSE, "logs", "keyconnect-api"], cwd=ROOT, capture_output=True, text=True, check=True)
    # logged by whichever sync saw the group first: the event-driven one (api log) or this full sync
    assert f"group {gid}: invalid keyconnect.sharing" in p.stderr + logs.stdout + logs.stderr
    state = json.loads(_py(RULES, gid, "0"))
    assert state["rules"] == DEFAULTS
    assert f"sharing_rules_invalid:{gid}" in state["alerts"]
