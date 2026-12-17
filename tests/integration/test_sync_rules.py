"""L2: sharing rules stored as one Keycloak group attribute bound the owners' limits (litellm-admin).
WP-sync, tasks 5.84, 5.13. The owner sets limits with the desktop route (`PUT /api/app/accounts/{id}/sharing`).
"""

import json
import uuid

import httpx
import kcmembership as members
import pytest
from kcstack import wait_until
from keyconnect_api.identity.rules import DEFAULTS
from test_sharing_api import account, people
from test_sync_admin import RULES
from test_sync_events import admin_client, full_sync, new_group
from test_sync_keys import _py
from test_sync_tenancy import facts


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)




def set_rules(kca, gid: str, rules: dict) -> None:
    """KeyConnect stores the rules (membership service, source cli)."""
    members.rules(gid, rules)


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


def test_new_group_has_the_realm_defaults_and_invalid_rules_are_refused(kca):
    """E1011 (5.13): a new group "labs" has the realm defaults; rules with highestLimit 73 are refused and the
    defaults stay."""
    gid = members.group(f"labs-{uuid.uuid4().hex[:6]}")
    try:
        members.rules(gid, {"highestLimit": 73})
        raise AssertionError("invalid rules accepted")
    except members.MembershipError as e:
        assert e.status == 400
    state = json.loads(_py(RULES, gid, "0"))
    assert state["rules"] in (None, DEFAULTS)
