# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""L2: usage of plans without quota headers on the real stack (change shared-plans-and-litellm-1-116, D1 to D2;
test-plan 5, 6a, 8, 9). Accounts overlay: sign-ins and usage endpoints on fake-oauth, answers from the fake provider.
"""

import json
import time
import uuid

import httpx
import kcmembership as members
import pytest
from kcstack import wait_until
from test_accounts_inactive import keycloak, rkc  # noqa: F401  (fixtures)
from test_accounts_logins import FAKE_OAUTH, POINT_AT_FAKE, _approve, _py, fo  # noqa: F401  (fixture)
from test_accounts_reasoning import _point, _post
from test_accounts_routing import keys  # noqa: F401  (fixture)
from test_shared_providers import GONE
from test_sharing_api import people
from test_sync_events import new_group

GLM, KIMI, CLAUDE = "zai/glm-4.6", "moonshotai/kimi-k2.6", "anthropic/claude-sonnet-4-5"

SHARE = """
import asyncio, json, sys, time, uuid
from keyconnect_api.accounts import logins, scope, service, shared
from keyconnect_api.catalog import runtime
who = scope.Actor(sys.argv[2], is_admin=True, source="LiteLLM plugin")
async def now(_):
    pass
async def main():
    d = service.get()
    sessions, cfg = runtime._deps()
    await runtime.ensure_live(sessions, cfg.model_map_dir)  # the served catalog the server process holds
    if sys.argv[1] == "key":
        t = time.monotonic()
        a = await shared.connect(d, who, sys.argv[3], {"api_key": sys.argv[4]}, None, int(sys.argv[5]), None, True)
        return print(json.dumps({"id": str(a.id), "took": time.monotonic() - t}))
    if sys.argv[1] == "start":
        kimi, caps = sys.argv[3] == "kimi", {"group_cap_pct": 30}
        st = await logins.start(d, who, "", sys.argv[3], None, None, kimi, shared=caps)
        return print(json.dumps({"login": str(st.login_id), "url": st.authorize_url, "code": st.user_code}))
    lid = uuid.UUID(sys.argv[3])
    if len(sys.argv) > 4:
        st = await shared.login_redirect(d, who, lid, sys.argv[4])
    else:
        await logins.run_device_login(d, lid, sleep=now)
        st = await shared.login_status(d, who, lid)
    print(json.dumps({"status": st.status, "id": str(st.account_id)}))
asyncio.run(main())
"""

POLL = """
import asyncio, sys, uuid
from keyconnect_api.accounts import quota, service
print(asyncio.run(quota.poll(service.get(), uuid.UUID(sys.argv[1]))))
"""


def zai(five: float, week: float | None = None) -> dict:
    """Z.ai's answer without reset times."""
    limits = [
        {"type": "TIME_LIMIT", "unit": 5, "number": 1, "percentage": 99},
        {"type": "TOKENS_LIMIT", "unit": 3, "number": 5, "percentage": five},
    ]
    if week is not None:
        limits.append({"type": "TOKENS_LIMIT", "unit": 6, "number": 1, "percentage": week})
    return {"code": 200, "msg": "ok", "success": True, "data": {"limits": limits, "level": "pro"}}


def _answers(fo, answers: dict) -> None:
    fo.post("/_control/usage", json=answers)


def _usage_calls(fo, secret: str) -> int:
    return sum(1 for c in fo.get("/_control/calls").json() if c["kind"] == "usage" and secret in (c["auth"] or ""))


def _ask(key: str, model: str) -> httpx.Response:
    body = {"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": f"hi {uuid.uuid4().hex[:6]}"}]}
    return _post(key, "/v1/messages", body)


def _first(key: str, model: str) -> httpx.Response:
    """The first request this LiteLLM replica can route (the other one may have stored the new deployment)."""
    got: list[httpx.Response] = []

    def routed() -> bool:
        got.append(_ask(key, model))
        return got[-1].status_code == 429 or got[-1].status_code == 200

    assert wait_until(routed, timeout=40, interval=1), got[-1].text
    return got[-1]


def _settled(rkc, aid: str, n: int) -> bool:
    return wait_until(lambda: rkc.zcard(f"kc:spend:{aid}") >= n, timeout=15, interval=0.2)


@pytest.fixture
def realm(keycloak, fo):
    """Two groups with a member each, a realm admin, and shared accounts removed at the end."""
    fo.post("/_control/reset")
    one, two = new_group(keycloak, "us-a"), new_group(keycloak, "us-b")
    root, ana = people(keycloak, one, "Root", "Ana")
    (bob,) = people(keycloak, two, "Bob")
    members.grant(root.id, members.ADMIN)
    made: list[str] = []
    yield root, (one, ana), (two, bob), made
    for aid in made:
        assert _py(GONE, aid, root.id) == "ok"
    fo.post("/_control/reset")


def _share_key(root, made: list[str], cap: int = 30) -> tuple[str, str, float]:
    secret = f"zai-{uuid.uuid4().hex}"
    got = json.loads(_py(SHARE, "key", root.id, "zai_glm", secret, str(cap)))
    made.append(got["id"])
    return got["id"], secret, got["took"]


def test_shared_plans_answer_the_first_request(realm, fo, keys):
    """Row 8: a Z.ai key, a Kimi and a Claude sign-in for all groups serve a member right after the connect; each usage
    endpoint was asked once."""
    root, (_, ana), _, made = realm
    _point()
    assert _py(POINT_AT_FAKE, FAKE_OAUTH, "claude") == "ok"
    reset = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
    answers = {
        "quota/limit": zai(7, 53),
        "coding/v1/usages": {"usages": {"limit_5h": {"used_ratio": 0.1, "reset_time": reset}}},
        "oauth/usage": {"five_hour": {"utilization": 5, "resets_at": reset}},
    }
    _answers(fo, answers)
    key = keys(ana.id)

    _, secret, _ = _share_key(root, made)
    r = _first(key, GLM)
    assert r.status_code == 200, r.text
    assert _usage_calls(fo, secret) == 1

    for provider, model in (("kimi", KIMI), ("claude", CLAUDE)):
        fo.post(
            "/_control/script",
            json={"kind": "x", "answers": [], "access_prefix": "jwt" if provider == "kimi" else "sk-"},
        )
        before = _usage_calls(fo, "Bearer")
        st = json.loads(_py(SHARE, "start", root.id, provider))
        who = f"{provider}-{uuid.uuid4().hex[:6]}"
        if st["code"]:
            fo.post("/_control/device", json={"user_code": st["code"], "account": who})
            done = json.loads(_py(SHARE, "finish", root.id, st["login"]))
        else:
            done = json.loads(_py(SHARE, "finish", root.id, st["login"], _approve(fo, st["url"], who)))
        assert done["status"] == "done", done
        made.append(done["id"])
        r = _first(key, model)
        assert r.status_code == 200, (provider, r.text)
        assert _usage_calls(fo, "Bearer") == before + 1, provider


def test_without_a_usage_endpoint_the_plan_stays_closed(realm, fo, keys, rkc):
    """What the release before did with every Z.ai plan: no usage, so nobody but an owner is served."""
    root, (_, ana), _, made = realm
    _point()
    aid, secret, _ = _share_key(root, made)
    assert _usage_calls(fo, secret) == 1 and not rkc.smembers(f"kc:acct:{aid}:windows")
    r = _first(keys(ana.id), GLM)
    assert r.status_code == 429 and "keyconnect_no_room" in r.text


def test_a_group_cap_holds_over_readings_without_reset_times(realm, fo, keys, rkc):
    """Row 5: group one uses 10% over three readings; its 10% cap closes the plan to it, group two is still served."""
    root, (one, ana), (_, bob), made = realm
    _point()
    _answers(fo, {"quota/limit": zai(0)})
    aid, _, _ = _share_key(root, made, cap=10)
    a = keys(ana.id)
    for n, used in enumerate((4, 7, 10), 1):
        r = _first(a, GLM)
        assert r.status_code == 200, (used, r.text)
        assert _settled(rkc, aid, n)
        _answers(fo, {"quota/limit": zai(used)})
        assert _py(POLL, aid) == "True"
    reset = rkc.hget(f"kc:win:{aid}:5h", "reset_ms")
    assert float(rkc.hget(f"kc:attr:{aid}:5h:{reset}", f"shared:{one}")) == 10
    refused = _ask(a, GLM)
    assert refused.status_code == 429 and "keyconnect_no_room" in refused.text
    assert _first(keys(bob.id), GLM).status_code == 200


def test_the_owners_limit_holds_between_two_readings(keycloak, fo, keys, rkc):
    """Row 6a: shared up to 50%, the reading says 49%, a request of 2% finished since: a member is not served before the
    next reading, the owner is."""
    fo.post("/_control/reset")
    _point()
    ben, priya = people(keycloak, new_group(keycloak, "us-own"), "Ben", "Priya")
    _answers(fo, {"quota/limit": zai(40)})
    r = ben.req("POST", "/api/app/accounts", json={"provider_id": "zai_glm", "api_key": f"zai-{uuid.uuid4().hex}"})
    assert r.status_code == 201, r.text
    aid = str(r.json()["account_id"] if "account_id" in r.json() else r.json()["id"])
    try:
        r = ben.req("PUT", f"/api/app/accounts/{aid}/sharing", json={"sharing_enabled": True, "limit_pct": 50})
        assert r.status_code == 200, r.text
        b, p = keys(ben.id), keys(priya.id)
        assert _first(p, GLM).status_code == 200  # 40%: room for others
        assert _settled(rkc, aid, 1)
        _answers(fo, {"quota/limit": zai(49)})
        assert _py(POLL, aid) == "True"
        tokens = float(rkc.lindex(f"kc:hist:{priya.id}:{GLM}", 0).split("|")[0])
        rkc.hset(f"kc:tpp:{aid}:5h", "rate", tokens / 2)  # one such request is 2%
        assert _first(b, GLM).status_code == 200
        assert _settled(rkc, aid, 2)
        assert float(rkc.hget(f"kc:win:{aid}:5h", "used_pct")) == pytest.approx(51, abs=0.1)
        rkc.hset(f"kc:tpp:{aid}:5h", "rate", tokens * 1000)  # a tiny next request: only the 51% closes it
        assert _ask(p, GLM).status_code == 429
        assert _ask(b, GLM).status_code == 200
        _answers(fo, {"quota/limit": zai(45)})
        assert _py(POLL, aid) == "True"
        rkc.hset(f"kc:tpp:{aid}:5h", "rate", tokens * 1000)
        assert _ask(p, GLM).status_code == 200
    finally:
        ben.req("DELETE", f"/api/app/accounts/{aid}")


@pytest.mark.parametrize("fault", ["slow", "500", "dropped"])
def test_a_failing_usage_endpoint_does_not_stop_the_connect(realm, fo, rkc, fault):
    """Row 9: connected within 15 s with unknown usage; the next reading not before 15 minutes."""
    root, _, _, made = realm
    _point()
    if fault == "slow":
        _answers(fo, {"quota/limit": zai(7)})
        fo.post("/_control/script", json={"kind": "usage", "answers": [], "delay_s": 11})
    else:
        fo.post("/_control/script", json={"kind": "usage", "answers": [[500 if fault == "500" else 0, {}]]})
    aid, secret, took = _share_key(root, made)
    fo.post("/_control/script", json={"kind": "usage", "answers": [], "delay_s": 0})
    assert took < 15 and not rkc.smembers(f"kc:acct:{aid}:windows")
    time.sleep(12)  # two ticks of both replicas
    assert _usage_calls(fo, secret) == 1
    now_ms, due = time.time() * 1000, int(rkc.get(f"kc:api:job:quotapoll:{aid}") or 0)
    assert 14 * 60_000 < due - now_ms <= 15 * 60_000
