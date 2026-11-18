# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""WP-accounts L2: accounts that are not active, a disabled owner and an owner's group move, on real Claude logins
(accounts overlay: fake-oauth logins, answers from the fake provider) with gifts and pins through the sharing API
(subscription-accounts "Accounts that are not active", "Accounts of a disabled owner", "Own accounts follow a group
change"). An admin disable is an admin `kc_status: paused` edit in LiteLLM, picked up by the reconcile pass.

Tasks 6.26, 6.27, 6.29, 6.50.
"""

import json
import time
import uuid

import httpx
import pytest
import redis
from kcstack import LITELLM, PROXY, REDIS_KC_PORT, wait_until
from test_accounts_logins import _approve, _py, fo  # noqa: F401  (fixture)
from test_accounts_reauth import SNAPSHOT
from test_accounts_refresh import _refresh, _state
from test_accounts_routing import TOKEN, keys  # noqa: F401  (fixture)
from test_sharing_api import Person, people
from test_sharing_gateway import move
from test_sync_deployments import admin_edit, reconcile, settled
from test_sync_events import admin_client, new_group

PAUSED_BY_ADMIN = "Paused by an admin"


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture
def rkc():
    c = redis.Redis(port=REDIS_KC_PORT, decode_responses=True)
    yield c
    c.close()


def _client(p: Person) -> httpx.Client:
    return httpx.Client(base_url=PROXY, headers=p.h, timeout=40)


def _connect(fo, owner: Person, *, sharing: bool = False, account_id: str | None = None) -> str:
    """Claude login through the app API (sign in again when `account_id` is set); a fresh usage snapshot."""
    with _client(owner) as c:
        body: dict = {"provider_id": "claude", **({"account_id": account_id} if account_id else {})}
        st = c.post("/api/app/logins", json=body)
        assert st.status_code == 201, st.text
        pid = f"in-{owner.id[:8]}"  # the same provider account on sign-in again
        url = _approve(fo, st.json()["authorize_url"], pid)
        done = c.post(f"/api/app/logins/{st.json()['login_id']}/redirect", json={"redirect_url": url})
        assert done.json()["status"] == "done", done.text
        aid = done.json()["account_id"]
        if sharing:
            r = c.put(f"/api/app/accounts/{aid}/sharing", json={"sharing_enabled": True, "limit_pct": 80})
            assert r.status_code == 200, r.text
    _py(SNAPSHOT, aid)
    return aid


def _turn(key: str, session: str | None = None, base: str = LITELLM["a"]) -> httpx.Response:
    return httpx.post(
        f"{base}/v1/messages",
        headers={
            "Authorization": f"Bearer {key}",
            "anthropic-version": "2023-06-01",
            **({"session-id": session} if session else {}),
        },
        json={
            "model": "anthropic/claude-sonnet-4-5",
            "max_tokens": 16,
            "messages": [{"role": "user", "content": f"hi {uuid.uuid4().hex[:6]}"}],
        },
        timeout=60,
    )


def _calls_on(fake, aid: str) -> int:
    token = _py(TOKEN, aid).strip()
    return sum(1 for r in fake.requests() if token in json.dumps(r.get("headers", {})))


def _gift(giver: Person, receiver: Person, aid: str, amount: float) -> str:
    ask = receiver.ask(aid, amount)
    assert ask.status_code == 201, ask.text
    r = giver.answer(ask.json()["ask_id"], amount=amount)
    assert r.status_code == 200, r.text
    return r.json()["gift"]["gift_id"]


def _queue(p: Person) -> list[dict]:
    return p.req("GET", "/api/app/queue").json()["items"]


def _served_by(fake, key: str, aid: str, session: str | None = None) -> bool:
    fake.reset()
    return _turn(key, session).status_code == 200 and _calls_on(fake, aid) == 1


def _message(r: httpx.Response) -> str:
    b = r.json()
    return str(b.get("message") or (b.get("error") or {}).get("message") or b)


def test_6_50_admin_disable_stops_pinned_gift_and_asks(keycloak, fo, fake, keys, litellm_admin, rkc):
    """X208: admin disables Ana's account while Tomás has a pinned conversation on his gift: his next turn makes
    0 calls on it; Priya's ask is rejected with "Paused by an admin"."""
    ana, tomas, priya = people(keycloak, new_group(keycloak, "acc-in"), "Ana", "Tomas", "Priya")
    aid = _connect(fo, ana)
    _gift(ana, tomas, aid, 10)
    key = keys(tomas.id)
    assert wait_until(lambda: _served_by(fake, key, aid, "conv-1"), timeout=30)
    assert rkc.zcard(f"kc:acct:{aid}:pins") >= 1
    admin_edit(litellm_admin, aid, kc_status="paused")
    settled(litellm_admin, lambda m: m[f"kc-acct-{aid}"]["model_info"]["kc_status"] == "paused")
    out = reconcile([aid])
    assert out["accounts"][aid][:2] == ["paused", True], out["accounts"][aid]
    fake.reset()
    _turn(key, "conv-1")
    assert _calls_on(fake, aid) == 0
    r = priya.ask(aid, 10)
    assert r.status_code >= 400 and PAUSED_BY_ADMIN in _message(r), r.text


def test_6_29_disabled_owner_re_enabled(keycloak, fo, fake, keys):
    """E225: Ana disabled while "Claude Pro" gives Tomás 10%; enabled again: the account is routable for Ana;
    Tomás's gift stays ended and is not in his queue."""
    ana, tomas = people(keycloak, new_group(keycloak, "acc-in"), "Ana", "Tomas")
    aid = _connect(fo, ana)
    gift = _gift(ana, tomas, aid, 10)
    assert any(i.get("gift_id") == gift for i in _queue(tomas))
    keycloak.put(f"/users/{ana.id}", json={"enabled": False}).raise_for_status()
    assert wait_until(lambda: _state(aid)["status"] == "paused", timeout=30), _state(aid)
    keycloak.put(f"/users/{ana.id}", json={"enabled": True}).raise_for_status()
    assert wait_until(lambda: _state(aid)["status"] == "active", timeout=30), _state(aid)
    from test_websec_bff import desktop_token

    ana.h["Authorization"] = f"Bearer {desktop_token({'username': ana.username, 'password': ana.password})}"
    assert wait_until(lambda: _served_by(fake, keys(ana.id), aid), timeout=30)
    assert all(i.get("gift_id") != gift for i in _queue(tomas))
    gifts = tomas.req("GET", "/api/app/gifts").json()
    assert all(g["gift_id"] != gift for g in gifts["received"]), gifts


def test_6_27_gift_keeps_its_place_after_sign_in_again(keycloak, fo, fake, keys):
    """E223: Kenji's account needs login; Ben's 15% gift on it is item 2 of Ben's queue; Kenji signs in again:
    the gift is still item 2, serves Ben again, amount 15%."""
    ana, kenji, ben = people(keycloak, new_group(keycloak, "acc-in"), "Ana", "Kenji", "Ben")
    first = _connect(fo, ana)
    kenjis = _connect(fo, kenji)
    g1 = _gift(ana, ben, first, 10)
    g2 = _gift(kenji, ben, kenjis, 15)

    def gifts() -> list[str | None]:
        return [i.get("gift_id") for i in _queue(ben) if i["kind"] == "gift"]

    assert gifts() == [g1, g2]
    fo.post("/_control/script", json={"kind": "refresh", "answers": [[400, {"error": "invalid_grant"}]]})
    _refresh(kenjis)
    assert _state(kenjis)["status"] == "needs_login"
    _connect(fo, kenji, account_id=kenjis)
    assert _state(kenjis)["status"] == "active"
    assert gifts() == [g1, g2]
    received = {g["gift_id"]: g for g in ben.req("GET", "/api/app/gifts").json()["received"]}
    assert float(received[g2]["amount"]) == 15.0
    _py(SNAPSHOT.replace("5.0", "100.0"), first)  # item 1 closed: item 2 serves
    time.sleep(1)
    assert wait_until(lambda: _served_by(fake, keys(ben.id), kenjis), timeout=30)


def test_6_26_own_account_follows_the_owner_to_another_group(keycloak, fo, fake, keys, rkc):
    """E222: Tomás has a pinned conversation on Ana's shared "Claude Pro"; Ana moves to "data": Tomás's next turn
    makes 0 calls on it; a "data" member can be served by it."""
    platform, data = new_group(keycloak, "acc-in"), new_group(keycloak, "acc-data")
    ana, tomas = people(keycloak, platform, "Ana", "Tomas")
    (dina,) = people(keycloak, data, "Dina")
    aid = _connect(fo, ana, sharing=True)
    key = keys(tomas.id)
    assert wait_until(lambda: _served_by(fake, key, aid, "conv-1"), timeout=30)
    assert rkc.zcard(f"kc:acct:{aid}:pins") >= 1
    move(keycloak, ana, data)
    assert wait_until(lambda: rkc.hget(f"kc:acct:{aid}", "group") == data, timeout=30)
    fake.reset()
    _turn(key, "conv-1")
    assert _calls_on(fake, aid) == 0
    assert wait_until(lambda: _served_by(fake, keys(dina.id), aid), timeout=30)
