# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""L2 (change group-admins-and-admin-plugin D18, task 8.2): providers shared with all groups on the real stack
(keyconnect-api, LiteLLM, the plugin). The plugin's "Add shared provider" handler runs in the keyconnect-api container
as a realm admin (the code `/kc-plugin/api/accounts/shared` runs after its auth checks).

- Another group's account is not callable: a member whose group has no DeepSeek account gets 404 although another
  group's account serves it; once a realm admin shares a DeepSeek key with all groups, the same request is served by
  it (lane `shared:<group>`, request event source `shared`).
- A sign-in shared with all groups (D30) serves every group up to its share of the limit windows; another realm admin
  signs in again after the provider ended it.
- A person's own server (no catalog price) costs what its owner entered: $0 never fills a $1 budget, a price counts
  tokens x price in LiteLLM, the request events and the weekly spend. A port nobody listens on is refused.
Accounts overlay (`accounts_compose.yaml`): the deployments point at the fake provider."""

import json
import uuid

import httpx
import kcmembership as members
import pytest
from kcstack import PROXY, wait_until
from test_accounts_inactive import _served_by, _turn, keycloak, rkc  # noqa: F401  (fixtures)
from test_accounts_logins import _approve, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_reasoning import FAKE, HI, POINT, _post, _upstream
from test_accounts_reauth import SNAPSHOT
from test_accounts_refresh import _refresh, _state
from test_accounts_routing import keys  # noqa: F401  (fixture)
from test_sharing_api import people
from test_sync_events import new_group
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
        # and Dan's model list (pi, Codex, ...) shows it, though nobody in his group has an account
        listed = httpx.get(f"{PROXY}/v1/models", headers={"Authorization": f"Bearer {keys(dan)}"}, timeout=30).json()
        assert "deepseek/deepseek-chat" in [m["id"] for m in listed["data"]], listed
        assert wait_until(lambda: (json.loads(_py(EVENT, dan)) or [None])[-1] == ["shared", other], timeout=30)
    finally:  # other tests expect no provider shared with all groups
        assert _py(GONE, added["id"], ben.uid) == "ok"


OWN = """
import asyncio, json, sys, types
from keyconnect_api.accounts import service
from keyconnect_api.catalog import runtime
from keyconnect_api.errors import KeyConnectError
from keyconnect_api.routes.plugin import accounts
service.get().base_hosts = lambda: ["fake-provider"]  # config.yaml `connect.allowedBaseHosts`; the slot has none
base, price_in, price_out, admin = sys.argv[1:5]
async def main():
    sessions, cfg = runtime._deps()
    await runtime.ensure_live(sessions, cfg.model_map_dir)
    fields = {"api_base": base, "input_price_per_1m": price_in, "output_price_per_1m": price_out}
    body = accounts.SharedIn(
        provider="custom_openai", api_key=sys.argv[5], fields=fields, weekly_budget_usd=1, group_cap_pct=100
    )
    try:
        r = await accounts.add_shared(body, types.SimpleNamespace(user_id=admin))
        print(json.dumps({"status": 201, **r}))
    except KeyConnectError as e:
        print(json.dumps({"status": e.status, "message": e.message}))
asyncio.run(main())
"""

COSTS = """
import asyncio, json, sys
from sqlalchemy import select
from keyconnect_api.db.models import RequestEventRow as E
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s:
        q = select(E.input_tokens, E.output_tokens, E.cost_list_usd, E.cost_estimate).where(E.user_id == sys.argv[1])
        print(json.dumps([[i, o, float(c), bool(e)] for i, o, c, e in (await s.execute(q)).all()]))
asyncio.run(main())
"""


def _own(base: str, price_in: str, price_out: str, admin_uid: str) -> dict:
    return json.loads(_py(OWN, base, price_in, price_out, admin_uid, f"sk-{uuid.uuid4().hex[:12]}"))


@pytest.mark.parametrize(("price_in", "price_out", "requests"), [("0", "0", 15), ("10000", "20000", 2)])
def test_own_server_costs_the_entered_price(ben, user, keys, fake, rkc, price_in, price_out, requests):
    rkc.set("kc:cfg:base_hosts", '["fake-provider"]')  # the same setting for the strategy's check
    added = _own(f"{FAKE}/v1", price_in, price_out, ben.uid)
    assert added["status"] == 201, added
    try:
        dan = f"dan-{uuid.uuid4().hex[:6]}"
        members.user(dan, f"{dan}@test.invalid", "Dan Other")
        members.join(dan, members.group(f"o-{uuid.uuid4().hex[:6]}"))
        listed = httpx.get(f"{PROXY}/v1/models", headers={"Authorization": f"Bearer {keys(dan)}"}, timeout=30).json()
        model = next(m["id"] for m in listed["data"] if m["id"].startswith("custom_openai/"))
        for i in range(requests):  # at the catalog's highest price 15 of these cost more than the $1 budget
            body = {"model": model, "max_tokens": 64, "messages": [{"role": "user", "content": f"hi {i}"}]}
            r = _post(keys(dan), "/v1/chat/completions", body)
            assert r.status_code == 200, (i, r.text)
            want = (10 * float(price_in) + 5 * float(price_out)) / 1e6  # the fake's usage: 10 in, 5 out
            assert float(r.headers.get("x-litellm-response-cost") or 0) == pytest.approx(want), dict(r.headers)
        assert wait_until(lambda: len(json.loads(_py(COSTS, dan))) == requests, timeout=30)
        assert json.loads(_py(COSTS, dan)) == [[10, 5, pytest.approx(want), False]] * requests
        spent = [float(x.split("|")[1]) for x in rkc.zrange(f"kc:spend:{added['id']}", 0, -1)]
        assert sum(spent) == pytest.approx(want * requests)
    finally:
        rkc.delete("kc:cfg:base_hosts")
        assert _py(GONE, added["id"], ben.uid) == "ok"


def test_a_port_nobody_listens_on_is_refused(ben, user):
    got = _own("http://fake-provider:9999/v1", "0", "0", ben.uid)
    assert got == {"status": 400, "message": "Nobody answers at this address. Check the API base."}


LOGIN = """
import asyncio, json, sys
from keyconnect_api.accounts import scope, service, shared
from keyconnect_api.errors import KeyConnectError
who = scope.Actor(sys.argv[2], is_admin=True, source="LiteLLM plugin")
async def main():
    d = service.get()
    try:
        if sys.argv[1] == "start":
            st = await shared.start_login(d, who, "claude", terms_confirmed=sys.argv[3] == "yes", group_cap_pct=30)
        elif sys.argv[1] == "again":
            st = await shared.relogin(d, who, sys.argv[3])
        else:
            st = await shared.login_redirect(d, who, __import__("uuid").UUID(sys.argv[3]), sys.argv[4])
            return print(json.dumps({"status": st.status, "id": str(st.account_id)}))
        print(json.dumps({"login": str(st.login_id), "url": st.authorize_url}))
    except KeyConnectError as e:
        print(json.dumps({"status": e.status, "message": e.message}))
asyncio.run(main())
"""


def test_shared_sign_in_serves_every_group_up_to_its_share(keycloak, fo, fake, keys, rkc):
    """D30: a realm admin signs in to Claude for all groups. Members of two groups are served by it; each request
    counts against its own group's share of the limit window; a group at its cap gets 429, the other is still served;
    after the provider ended the sign-in, another realm admin signs in again and the caps are unchanged."""
    assert _py(LOGIN, "start", "root", "no").strip().startswith('{"status": 400')
    one, two = new_group(keycloak, "sh-a"), new_group(keycloak, "sh-b")
    root, sue, ana = people(keycloak, one, "Root", "Sue", "Ana")
    (bob,) = people(keycloak, two, "Bob")
    for p in (root, sue):
        members.grant(p.id, members.ADMIN)
    st = json.loads(_py(LOGIN, "start", root.id, "yes"))
    account = f"co-{uuid.uuid4().hex[:8]}"
    done = json.loads(_py(LOGIN, "finish", root.id, st["login"], _approve(fo, st["url"], account)))
    assert done["status"] == "done", done
    aid = done["id"]
    try:
        _py(SNAPSHOT, aid)
        a, b = keys(ana.id), keys(bob.id)
        assert wait_until(lambda: _served_by(fake, a, aid), timeout=30)
        assert wait_until(lambda: _served_by(fake, b, aid), timeout=30)
        windows = rkc.smembers(f"kc:acct:{aid}:windows")
        attr = {w: f"kc:attr:{aid}:{w}:{rkc.hget(f'kc:win:{aid}:{w}', 'reset_ms')}" for w in windows}
        assert windows and all(set(rkc.hgetall(k)) >= {f"shared:{one}", f"shared:{two}"} for k in attr.values())
        assert float(rkc.hget(f"kc:acct:{aid}:caps", one)) == 30
        rkc.hset(next(iter(attr.values())), f"shared:{one}", "30")  # group one used its whole share
        refused = _turn(a)
        assert refused.status_code == 429, refused.text
        assert _served_by(fake, b, aid)

        fo.post("/_control/script", json={"kind": "refresh", "answers": [[400, {"error": "invalid_grant"}]]})
        _refresh(aid)
        assert _state(aid)["status"] == "needs_login"
        assert _turn(b).status_code != 200
        st = json.loads(_py(LOGIN, "again", sue.id, aid))
        done = json.loads(_py(LOGIN, "finish", sue.id, st["login"], _approve(fo, st["url"], account)))
        assert (done["status"], done["id"]) == ("done", aid)
        assert _state(aid)["status"] == "active" and float(rkc.hget(f"kc:acct:{aid}:caps", two)) == 30
        assert wait_until(lambda: _served_by(fake, b, aid), timeout=30)
    finally:  # other tests expect no provider shared with all groups
        assert _py(GONE, aid, root.id) == "ok"
