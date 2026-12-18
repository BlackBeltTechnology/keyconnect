# ruff: noqa: F811  (pytest fixtures imported from other test modules are parameters here)
"""L2 (change group-admins-and-admin-plugin 8.15, 5.3/6.14 server side, stream F): a group admin's spare-order save
in the web client takes effect on the next request without the Keycloak sync (the rules write mirrors the order into
redis-kc in the same request), and the editor's preview names the account the next routing decision uses.

Ben and Carol each share a DeepSeek key with the group; Bob has no account. Ana (group admin) puts Ben first, then
Carol first: each time the preview's choice and the account that served Bob's next new conversation (the key the
fake provider saw) agree. Accounts overlay (`accounts_compose.yaml`): the DeepSeek definition points at the fake
provider."""

import uuid

import httpx
import kcmembership as members
import pytest
from kcstack import PROXY
from test_accounts_logins import APP, _py, fo  # noqa: F401  (fixtures)
from test_accounts_reasoning import FAKE, POINT, _post
from test_accounts_routing import keys  # noqa: F401  (fixture)
from test_group_admin_l2 import _person, _write
from test_websec_bff import admin, desktop_token  # noqa: F401  (fixture)

MODEL = "deepseek/deepseek-chat"


@pytest.fixture(scope="module")
def world(admin, fo):
    assert _py(POINT, "https://unused.invalid", f"deepseek={FAKE}/v1").strip() == "ok"
    tag = uuid.uuid4().hex[:6]
    gid = members.group(f"order-{tag}")
    ana = _person(admin, gid, "Ana")
    members.grant(ana["uid"], members.GROUP_ADMIN)
    owners = {}
    for first in ("Ben", "Carol"):
        p = _person(admin, gid, first)
        app = httpx.Client(
            base_url=PROXY,
            headers={**APP, "Authorization": f"Bearer {desktop_token(p)}"},
            timeout=40,
        )
        secret = f"sk-{first.lower()}-{uuid.uuid4().hex[:8]}"
        r = app.post("/api/app/accounts", json={"provider_id": "deepseek", "api_key": secret, "weekly_budget_usd": 50})
        assert r.status_code == 201, r.text
        s = app.put(f"/api/app/accounts/{r.json()['id']}/sharing", json={"sharing_enabled": True, "limit_pct": 50})
        assert s.status_code == 200, s.text
        owners[first] = {**p, "secret": secret, "account": r.json()["id"], "app": app}
    bob = _person(admin, gid, "Bob")
    yield {"gid": gid, "ana": ana, "owners": owners, "bob": bob}
    for o in owners.values():
        o["app"].close()


def _served_by(fake_requests: list[dict], owners: dict) -> str | None:
    for r in reversed(fake_requests):
        auth = (r.get("headers") or {}).get("authorization", "")
        for first, o in owners.items():
            if o["secret"] in auth:
                return first
    return None


def _set_order(ana: dict, order: list[dict]) -> None:
    st = ana["browser"].get("/api/web/group").json()
    r = _write(ana, "PUT", "/api/web/group/settings", json={"token": st["token"], "spareOrder": order})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("first", ["Ben", "Carol", "Ben"])
def test_preview_and_next_request_agree(world, keys, fake, first):
    w, owners = world, world["owners"]
    default = w["ana"]["browser"].get("/api/web/group").json()["default_order"]
    order = [{"key": "owner", "rank": [owners[first]["uid"]]}, *default]
    _set_order(w["ana"], order)  # no Keycloak sync: the next request already sees it
    pv = _write(
        w["ana"],
        "POST",
        "/api/web/group/preview",
        json={"user_id": w["bob"]["uid"], "model": MODEL, "spareOrder": order},
    )
    assert pv.status_code == 200, pv.text
    assert pv.json()["choice"]["owner_id"] == owners[first]["uid"], pv.json()
    fake.reset()
    body = {
        "model": MODEL,
        "max_tokens": 32,
        "messages": [{"role": "user", "content": f"new conversation {uuid.uuid4()}"}],
    }
    sent = _post(keys(w["bob"]["uid"]), "/v1/chat/completions", body)
    assert sent.status_code == 200, sent.text
    assert _served_by(fake.requests(), owners) == first
