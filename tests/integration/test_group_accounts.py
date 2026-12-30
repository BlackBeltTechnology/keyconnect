# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""L2 (change group-admins-and-admin-plugin D24, task 9.9): a group admin connects an API-key group account through
the real stack (keyconnect-api, LiteLLM, the plugin); a member of the group with no account of their own is served by
it through the group's spare tokens. A metered key (DeepSeek, weekly budget): percent plans serve others only with a
fresh usage snapshot. Accounts overlay (`accounts_compose.yaml`): the deployment points at the fake provider."""

import uuid

import kcmembership as members
from test_accounts_logins import _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_reasoning import FAKE, HI, POINT, _post, _upstream
from test_accounts_routing import keys  # noqa: F401  (fixture)
from test_websec_bff import user  # noqa: F401  (fixture)

ACCOUNT = """
import asyncio, json, sys, uuid
from keyconnect_api.db.models import Account
from keyconnect_api.identity import store

async def main():
    async with store.sessions()() as s:
        a = await s.get(Account, uuid.UUID(sys.argv[1]))
        print(json.dumps([a.owner_id, a.group_id, a.managed_by, a.sharing_enabled, a.limit_pct]))
asyncio.run(main())
"""


def test_member_request_routes_through_the_group_account(ben, user, keys, fake):
    gid = user["group"][0]
    members.grant(ben.uid, members.GROUP_ADMIN)  # Ben runs his group
    assert _py(POINT, "https://unused.invalid", f"deepseek={FAKE}/v1").strip() == "ok"
    key = {"provider_id": "deepseek", "api_key": f"sk-{uuid.uuid4().hex[:8]}", "weekly_budget_usd": 50}
    r = ben.post("/api/app/accounts", json={**key, "for_group": gid})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert r.json()["managed_by"]["user_id"] == ben.uid
    assert _py(ACCOUNT, aid).strip() == f'[null, "{gid}", "{ben.uid}", true, 100]'
    other = ben.post("/api/app/accounts", json={**key, "for_group": members.group(f"o-{uuid.uuid4().hex[:6]}")})
    assert other.status_code == 403  # another group's account

    bob = f"bob-{uuid.uuid4().hex[:6]}"
    members.user(bob, f"{bob}@test.invalid", "Bob Member")
    members.join(bob, gid)  # a member with no account of his own
    body = {"model": "deepseek/deepseek-chat", "max_tokens": 64, "messages": [HI]}
    sent = _post(keys(bob), "/v1/chat/completions", body)
    assert sent.status_code == 200, sent.text
    assert _upstream(fake, "deepseek-chat"), "the group account's provider got the request"
