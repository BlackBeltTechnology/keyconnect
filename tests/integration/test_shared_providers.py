# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""L2 (change group-admins-and-admin-plugin D18, task 8.2): providers shared with all groups on the real stack
(keyconnect-api, LiteLLM, the plugin). The plugin's "Add shared provider" handler runs in the keyconnect-api container
as a realm admin (the code `/kc-plugin/api/accounts/shared` runs after its auth checks).

- Another group's account is not callable: a member whose group has no DeepSeek account gets 404 although another
  group's account serves it; once a realm admin shares a DeepSeek key with all groups, the same request is served by
  it (lane `shared:<group>`, request event source `shared`).
- A subscription login can't be shared with all groups: 422.
Accounts overlay (`accounts_compose.yaml`): the deployments point at the fake provider."""

import json
import uuid

import kcmembership as members
from kcstack import wait_until
from test_accounts_logins import _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_reasoning import FAKE, HI, POINT, _post, _upstream
from test_accounts_routing import keys  # noqa: F401  (fixture)
from test_websec_bff import user  # noqa: F401  (fixture)

ADD = """
import asyncio, json, sys, types
from keyconnect_api.catalog import runtime
from keyconnect_api.errors import KeyConnectError
from keyconnect_api.routes.plugin import accounts
provider, key, admin = sys.argv[1:4]
who = types.SimpleNamespace(user_id=admin)
async def main():
    sessions, cfg = runtime._deps()
    await runtime.ensure_live(sessions, cfg.model_map_dir)  # the served catalog the server process holds
    try:
        r = await accounts.add_shared(accounts.SharedIn(provider=provider, api_key=key, weekly_budget_usd=200), who)
        print(json.dumps({"status": 201, **r}))
    except KeyConnectError as e:
        print(json.dumps({"status": e.status, "message": e.message}))
asyncio.run(main())
"""

GONE = """
import asyncio, sys, uuid
from keyconnect_api.accounts import disconnect, scope, service
asyncio.run(disconnect.disconnect(service.get(), scope.Actor(sys.argv[2], is_admin=True), uuid.UUID(sys.argv[1])))
print("ok")
"""

EVENT = """
import asyncio, json, sys
from sqlalchemy import select
from keyconnect_api.db.models import RequestEventRow
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s:
        q = select(RequestEventRow.source, RequestEventRow.group_id).where(RequestEventRow.user_id == sys.argv[1])
        print(json.dumps([list(r) for r in (await s.execute(q.order_by(RequestEventRow.ts))).all()]))
asyncio.run(main())
"""


def _add(provider: str, key: str, admin_uid: str) -> dict:
    return json.loads(_py(ADD, provider, key, admin_uid))


def test_shared_key_serves_every_group_and_other_groups_accounts_stay_closed(ben, user, keys, fake):
    gid = user["group"][0]
    members.grant(ben.uid, members.GROUP_ADMIN)
    assert _py(POINT, "https://unused.invalid", f"deepseek={FAKE}/v1").strip() == "ok"
    team = {"provider_id": "deepseek", "api_key": f"sk-{uuid.uuid4().hex[:12]}", "weekly_budget_usd": 50}
    assert ben.post("/api/app/accounts", json={**team, "for_group": gid}).status_code == 201  # Ben's group only

    other = members.group(f"o-{uuid.uuid4().hex[:6]}")
    dan = f"dan-{uuid.uuid4().hex[:6]}"
    members.user(dan, f"{dan}@test.invalid", "Dan Other")
    members.join(dan, other)
    body = {"model": "deepseek/deepseek-chat", "max_tokens": 64, "messages": [HI]}
    refused = _post(keys(dan), "/v1/chat/completions", body)
    assert refused.status_code == 404, refused.text  # a non-shared account is not callable by another team

    added = _add("deepseek", f"sk-company-{uuid.uuid4().hex[:12]}", ben.uid)
    assert added["status"] == 201, added
    try:
        served = _post(keys(dan), "/v1/chat/completions", body)
        assert served.status_code == 200, served.text
        assert _upstream(fake, "deepseek-chat")
        assert wait_until(lambda: (json.loads(_py(EVENT, dan)) or [None])[-1] == ["shared", other], timeout=30)
    finally:  # other tests expect no provider shared with all groups
        assert _py(GONE, added["id"], ben.uid) == "ok"


def test_subscription_login_is_not_shared_with_all_groups(ben):
    r = _add("claude", "unused", ben.uid)
    assert r == {"status": 422, "message": "Subscription logins can't be shared with all groups"}
