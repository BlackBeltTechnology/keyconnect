"""L2: sharing state reaching the gateway (settings, stop, queue order, ties) on the real LiteLLM replicas. WP-sharing.

People are Keycloak users (SPI-mirrored into Postgres and redis-kc); each account is an `accounts` row plus the
KcWorld deployment and redis-kc hash under the same id (WP-accounts' connect flow writes both in production).
Sharing actions go through Caddy with kc-desktop bearers; requests go to LiteLLM replica B.
"""

import subprocess
import time
import uuid

import httpx
import pytest
import redis
from kcfixtures import KcWorld
from kcstack import COMPOSE, LITELLM, PROXY, REDIS_KC_PORT, ROOT, wait_until
from test_sharing_api import _py, account, people
from test_sync_events import admin_client, full_sync, new_group

B = LITELLM["b"]


class World(KcWorld):
    """KcWorld with ids taken as given (real user, group and account ids)."""

    def id(self, name: str) -> str:
        return name


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture
def world(litellm_admin):
    w = World(litellm_admin["a"])
    yield w
    w.close()


def connect(world: World, owner, label: str, *, sharing: bool = True, used_pct: float = 10.0, **kw) -> str:
    aid = str(uuid.uuid4())
    account(owner, id=aid, deployment_id=f"dep-{aid}", label=label, sharing=sharing, **kw)
    world.account(aid, owner.id, owner.group, used_pct=used_pct, sharing="1" if sharing else "0")
    return aid


def chat(key: str, model: str, base: str = B, session: str | None = None) -> httpx.Response:
    return httpx.post(
        f"{base}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", **({"x-session-id": session} if session else {})},
        json={"model": model, "messages": [{"role": "user", "content": f"hi {uuid.uuid4().hex}"}]},
        timeout=60,
    )


def served(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def served_by(fake, key: str, model: str, aid: str, **kw) -> bool:
    """Replica B knows the deployment and routes the request to `aid`."""
    fake.reset()
    r = chat(key, model, **kw)
    return r.status_code == 200 and served(fake) == [aid]


def test_sharing_off_applies_on_the_other_replica(keycloak, world, fake):
    """E273 (8.3): Ben turns sharing off via api (Caddy); Priya's request via LiteLLM B 1 s later: 0 calls on
    "GLM Coding Plan"."""
    ben, kenji, priya = people(keycloak, new_group(keycloak, "shg"), "Ben", "Kenji", "Priya")
    glm = connect(world, ben, "GLM Coding Plan")
    key = world.key(priya.id)
    assert wait_until(lambda: served_by(fake, key, world.model, glm), timeout=30)
    other = connect(world, kenji, "Kenji GLM", used_pct=50.0)
    r = ben.req("PUT", f"/api/app/accounts/{glm}/sharing", json={"sharing_enabled": False, "limit_pct": 60})
    assert r.status_code == 200 and r.json()["sharing_enabled"] is False, r.text
    time.sleep(1)
    fake.reset()
    assert chat(key, world.model).status_code == 200
    assert served(fake) == [other]


def test_stopped_gift_is_not_served(keycloak, world, fake):
    """X220 (8.45): Ben stops Tomás's 15% gift via api (Caddy); Tomás's request via LiteLLM B 1 s later is not
    served from it; the gift leaves Tomás's queue; the app has the row to say "Tomás no longer gets tokens from
    Claude Max 20x"."""
    ben, tomas = people(keycloak, new_group(keycloak, "shg"), "Ben", "Tomas")
    max20 = connect(world, ben, "Claude Max 20x", sharing=False)
    ask = tomas.ask(max20, 15)
    assert ask.status_code == 201, ask.text
    gift = ben.answer(ask.json()["ask_id"], amount=15).json()["gift"]
    key = world.key(tomas.id)
    assert wait_until(lambda: served_by(fake, key, world.model, max20), timeout=30)
    given = ben.req("GET", "/api/app/gifts").json()["given"]
    assert [(g["receiver"]["name"], g["account_label"], float(g["amount"])) for g in given] == [
        ("Tomas Sharing", "Claude Max 20x", 15.0)
    ]
    assert ben.req("DELETE", f"/api/app/gifts/{gift['gift_id']}").status_code == 204
    time.sleep(1)
    fake.reset()
    assert chat(key, world.model).status_code in (404, 429)
    assert max20 not in served(fake)
    assert [i["kind"] for i in tomas.req("GET", "/api/app/queue").json()["items"]] == ["spare"]
    assert ben.req("GET", "/api/app/gifts").json()["given"] == []


def test_queue_picks_first_serving_item(kc, fake):
    """E292 (8.22): (a) no group account serves the model: 404 keyconnect_model_not_available; (b) the serving
    accounts are all closed, resets at +40 min and +3 h: 429 keyconnect_no_room, Retry-After 2400."""
    priya = kc.user("priya", "data")
    key = kc.key(priya)
    kc.account("A", kc.id("ana"), "data", models=["something-else"])
    r = chat(key, kc.model, base=LITELLM["a"])
    assert r.status_code == 404 and "keyconnect_model_not_available" in r.text, r.text
    soon = kc.account("S", kc.id("ben"), "data", used_pct=100.0)
    kc.account("L", kc.id("kenji"), "data", used_pct=100.0)
    kc.r.hset(f"kc:win:{soon}:5h", "reset_ms", str(kc.now_ms() + 2400 * 1000))
    r = chat(key, kc.model, base=LITELLM["a"])
    assert r.status_code == 429 and "keyconnect_no_room" in r.text, r.text
    assert int(r.headers["retry-after"]) in (2399, 2400)
    assert served(fake) == []


def move(keycloak: httpx.Client, person, to_group: str) -> None:
    keycloak.delete(f"/users/{person.id}/groups/{person.group}").raise_for_status()
    keycloak.put(f"/users/{person.id}/groups/{to_group}").raise_for_status()


def ask_status(account_id: str) -> list[str]:
    return [a["status"] for a in _py("state", account=account_id)["asks"]]  # type: ignore[index]


@pytest.mark.xfail(
    strict=True,
    reason="WP-sync: tenancy.move_owned moves the owner's accounts in Postgres only; the redis-kc account hash "
    "and kc:group:*:accounts keep the old group, so the gateway still serves Priya from Ana's account",
)
def test_group_move_ends_ties_and_pins(keycloak, world, fake):
    """E294 (8.24): Priya has a waiting ask to Ana's account and a pinned conversation on it; Ana moves group:
    the ask is closed and Priya's next turn makes 0 calls on Ana's account."""
    ana, kenji, priya = people(keycloak, new_group(keycloak, "shg"), "Ana", "Kenji", "Priya")
    anas = connect(world, ana, "Claude Pro")
    assert priya.ask(anas, 10).status_code == 201
    key = world.key(priya.id)
    assert wait_until(lambda: served_by(fake, key, world.model, anas, session="conv-1"), timeout=30)
    other = connect(world, kenji, "Kenji Pro", used_pct=50.0)
    move(keycloak, ana, new_group(keycloak, "shg-data"))
    assert wait_until(lambda: ask_status(anas) == ["closed"], timeout=20), ask_status(anas)
    fake.reset()
    assert chat(key, world.model, session="conv-1").status_code == 200
    assert served(fake) == [other]


@pytest.fixture
def no_event_listener(keycloak):
    cfg = keycloak.get("/events/config").json()
    off = {**cfg, "eventsListeners": [x for x in cfg["eventsListeners"] if x != "keyconnect-events"]}
    keycloak.put("/events/config", json=off).raise_for_status()
    yield
    keycloak.put("/events/config", json=cfg).raise_for_status()


def test_group_move_without_events_ends_ties_at_full_sync(keycloak, world, no_event_listener):
    """X218 (8.43): Keycloak event listener disabled; Ana moved group: by the first full sync Tomás's gift
    from Ana ended, Ana's asks closed, her queue cleared (own accounts and the new group's spare tokens)."""
    ana, ben, tomas = people(keycloak, new_group(keycloak, "shg"), "Ana", "Ben", "Tomas")
    anas, bens = connect(world, ana, "Claude Pro"), connect(world, ben, "Ben Pro")
    ask = tomas.ask(anas, 10).json()["ask_id"]
    assert ana.answer(ask, amount=10).status_code == 200
    assert ana.ask(bens, 10).status_code == 201
    move(keycloak, ana, new_group(keycloak, "shg-data"))
    time.sleep(3)
    assert ask_status(bens) == ["open"]  # no event reached KeyConnect
    full_sync()  # the 5-minute full sync
    assert [g["status"] for g in _py("state", account=anas)["gifts"]] == ["ended"]  # type: ignore[index]
    assert ask_status(bens) == ["closed"]
    assert [i["kind"] for i in tomas.req("GET", "/api/app/queue").json()["items"]] == ["spare"]
    items = ana.req("GET", "/api/app/queue").json()["items"]
    assert [(i["kind"], i.get("account_id")) for i in items] == [("own", anas), ("spare", None)]


def test_queue_order_survives_restart(keycloak, world, fake):
    """E293 (8.23): Own-1, Own-2, Gift-A, Spare reordered to Gift-A, Own-1, Own-2, Spare; restart keyconnect-api
    and redis-kc: the order survives and the next new conversation tries Gift-A first."""
    ben, kenji = people(keycloak, new_group(keycloak, "shg"), "Ben", "Kenji")
    own1 = connect(world, ben, "Own 1", used_pct=5.0)
    own2 = connect(world, ben, "Own 2", used_pct=5.0)
    kenjis = connect(world, kenji, "Gift A", sharing=False)
    ask = ben.ask(kenjis, 10).json()["ask_id"]
    gift = kenji.answer(ask, amount=10).json()["gift"]["gift_id"]
    q = ben.req("GET", "/api/app/queue").json()["items"]
    assert [(i["kind"], i["account_id"] or i["gift_id"]) for i in q] == [
        ("own", own1),
        ("own", own2),
        ("gift", gift),
        ("spare", None),
    ]
    order = [q[2], q[0], q[1], q[3]]
    r = ben.req("PUT", "/api/app/queue", json={"items": order})
    assert r.status_code == 200 and r.json()["items"] == order, r.text
    rkc = redis.Redis(port=REDIS_KC_PORT, decode_responses=True)
    want = [f"gift:{gift}", f"own:{own1}", f"own:{own2}", "spare"]
    assert rkc.lrange(f"kc:queue:{ben.id}", 0, -1) == want
    rkc.delete(f"kc:queue:{ben.id}")  # rebuilt from Postgres at api start
    time.sleep(1.5)  # appendfsync everysec
    subprocess.run([*COMPOSE, "restart", "redis-kc", "keyconnect-api"], cwd=ROOT, check=True, capture_output=True)

    def api_up() -> bool:
        try:
            return httpx.get(f"{PROXY}/healthz", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    assert wait_until(api_up, timeout=90)
    assert wait_until(lambda: rkc.lrange(f"kc:queue:{ben.id}", 0, -1) == want, timeout=30)
    assert ben.req("GET", "/api/app/queue").json()["items"] == order
    key = world.key(ben.id)
    assert wait_until(lambda: served_by(fake, key, world.model, kenjis), timeout=60)
