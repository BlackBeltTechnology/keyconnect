"""L2: durable ledger state rehydrated from Postgres after redis-kc comes back empty (WP-gateway, gateway/durable.py).

redis-kc "restarted empty" = FLUSHALL on the slot's redis-kc (the store keeps nothing on disk to reload); the
api watcher sees `kc:mirror:ready` gone and rewrites cooldowns, accounts, gifts/queues and membership, ready last.
"""

import json
import os
import subprocess
import uuid

import httpx
import pytest
from kcstack import COMPOSE, LITELLM, ROOT, wait_until
from test_kpi_stream import sql
from test_sharing_api import people
from test_sharing_gateway import World, connect, move
from test_sync_events import admin_client, new_group

A = LITELLM["a"]


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture
def world(litellm_admin):
    w = World(litellm_admin["a"])
    yield w
    w.close()


def _chat(key: str, model: str) -> httpx.Response:
    return httpx.post(
        f"{A}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": f"hi {uuid.uuid4().hex}"}]},
        timeout=60,
    )


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True, capture_output=True, timeout=300)


def restart_empty() -> None:
    """redis-kc killed and its AOF lost: kill, drop the container and its volume, start a fresh one."""
    compose("kill", "redis-kc")
    compose("rm", "-f", "redis-kc")
    project = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")  # compose.yaml `name:`
    subprocess.run(["docker", "volume", "rm", f"{project}_redis-kc-data"], capture_output=True, check=True)
    compose("up", "-d", "--wait", "redis-kc")


def _models(aid: str, model: str) -> None:
    sql(f"""update accounts set models = '["{model}"]' where id = '{aid}'""")


def _gift(giver, receiver, account: str, amount: float) -> str:
    ask = receiver.ask(account, amount)
    assert ask.status_code == 201, ask.text
    r = giver.answer(ask.json()["ask_id"], amount=amount)
    assert r.status_code == 200, r.text
    return r.json()["gift"]["gift_id"]


def test_redis_kc_restarted_empty_rehydrates_queue_limit_and_cooldown(keycloak, world, fake):
    """E110 (3.14) + spec "Ledger Redis restarted empty": Priya's queue reordered to (Cara's gift, Ana's gift),
    Ana's limit 60, a running cooldown on Kenji's account, 3 pins and 4 live reservations; redis-kc restarted empty;
    after rehydration queue order Cara, Ana, limit 60 and the cooldown are back before `kc:mirror:ready`; pins 0 and
    reservations 0."""
    ana, cara, kenji, priya = people(keycloak, new_group(keycloak, "rehy"), "Ana", "Cara", "Kenji", "Priya")
    ana_acct = connect(world, ana, "Ana Claude", sharing=False, limit_pct=60)
    cara_acct = connect(world, cara, "Cara Claude", sharing=False)
    kenji_acct = connect(world, kenji, "Kenji Claude", sharing=False)
    g_ana = _gift(ana, priya, ana_acct, 10)
    g_cara = _gift(cara, priya, cara_acct, 10)
    items = priya.req("GET", "/api/app/queue").json()["items"]
    by_gift = {i.get("gift_id"): i for i in items}
    order = [by_gift[g_cara], by_gift[g_ana], *[i for i in items if i.get("gift_id") not in (g_ana, g_cara)]]
    r = priya.req(
        "PUT",
        "/api/app/queue",
        json={"items": [{k: i[k] for k in ("kind", "account_id", "gift_id") if i.get(k) is not None} for i in order]},
    )
    assert r.status_code == 200, r.text
    queue_key = f"kc:queue:{priya.id}"
    want = world.r.lrange(queue_key, 0, -1)
    assert want[:2] == [f"gift:{g_cara}", f"gift:{g_ana}"]

    # a provider 429 with Retry-After 1200 s on Kenji's own request: cooldown signal persisted to Postgres
    fake.set(kenji_acct, status=429, headers={"retry-after": "1200"}, times=5)
    _chat(world.key(kenji.id), world.model)
    assert wait_until(
        lambda: sql(f"select count(*) from cooldowns where account_id = '{kenji_acct}'") == [["1"]], timeout=30
    )
    until = int(world.r.hget(f"kc:cool:{kenji_acct}", "until_ms") or 0)
    assert until > world.now_ms() + 600_000

    for i in range(3):
        world.r.hset(f"kc:pin:rehy{i}:{uuid.uuid4().hex}", mapping={"account_id": ana_acct})
    for i in range(4):
        world.r.zadd(f"kc:acct:{ana_acct}:resv", {f"r{i}": world.now_ms() + 600_000})

    world.r.flushall()
    assert wait_until(lambda: world.r.exists("kc:mirror:ready") == 1, timeout=30)
    assert world.r.lrange(queue_key, 0, -1) == want
    assert world.r.hget(f"kc:acct:{ana_acct}", "limit_pct") == "60"
    assert int(world.r.hget(f"kc:cool:{kenji_acct}", "until_ms") or 0) == until
    assert json.loads(world.r.get(f"kc:group:{priya.group}:rules") or "null") is not None
    assert priya.id in world.r.smembers(f"kc:group:{priya.group}:members")
    assert list(world.r.scan_iter(match="kc:pin:*")) == []
    assert world.r.zcard(f"kc:acct:{ana_acct}:resv") == 0


def test_redis_kc_killed_rehydrates_gifts_and_limits_and_routes_again(keycloak, world, fake):
    """X210 (7.59) second half (degraded half: test_gateway_degraded.py): Priya has her own account A and a 10%
    gift from Ben's account (limit 70); redis-kc killed with its data lost; after the restart the gift and the
    limit are rehydrated from Postgres, reservations are empty, and Priya's request is served by A again."""
    ben, priya = people(keycloak, new_group(keycloak, "rehy"), "Ben", "Priya")
    own = connect(world, priya, "Priya Claude", sharing=False)
    bens = connect(world, ben, "Ben Claude", sharing=False, limit_pct=70)
    for aid in (own, bens):
        _models(aid, world.model)
    gift = _gift(ben, priya, bens, 10)
    world.r.zadd(f"kc:acct:{bens}:resv", {"r1": world.now_ms() + 600_000})
    restart_empty()
    assert wait_until(lambda: world.r.exists("kc:mirror:ready") == 1, timeout=30)
    assert world.r.hget(f"kc:gift:{gift}", "receiver") == priya.id
    assert gift in world.r.smembers(f"kc:acct:{bens}:gifts")
    assert world.r.hget(f"kc:acct:{bens}", "limit_pct") == "70"
    assert world.r.zcard(f"kc:acct:{bens}:resv") == 0
    key = world.key(priya.id)
    world.r.hset(
        f"kc:win:{own}:5h",
        mapping={
            "used_pct": "10",
            "reset_ms": str(world.now_ms() + 3_600_000),
            "source": "header",
            "observed_ms": str(world.now_ms()),
            "length_s": "18000",
        },
    )
    world.r.sadd(f"kc:acct:{own}:windows", "5h")

    def own_serves() -> bool:
        fake.reset()
        return _chat(key, world.model).status_code == 200 and [r["body"]["model"] for r in fake.requests()] == [own]

    assert wait_until(own_serves, timeout=60)


def test_flushed_ledger_and_api_restart_rehydrate_membership(keycloak, world, fake):
    """X213 (7.62): Ana moved from her old group to "data"; redis-kc flushed and keyconnect-api restarted; after
    api health is green Ana's request is routed only to "data" accounts (membership rehydrated from Postgres)."""
    old, data = new_group(keycloak, "rehy-old"), new_group(keycloak, "rehy-data")
    ana, ben = people(keycloak, old, "Ana", "Ben")
    (kenji,) = people(keycloak, data, "Kenji")
    bens = connect(world, ben, "Ben Claude")
    kenjis = connect(world, kenji, "Kenji Claude")
    for aid in (bens, kenjis):
        _models(aid, world.model)
    move(keycloak, ana, data)
    ana.group = data
    assert wait_until(ana.in_group, timeout=30)
    world.r.flushall()
    compose("restart", "keyconnect-api", "api-b")
    assert wait_until(lambda: world.r.exists("kc:mirror:ready") == 1, timeout=90)
    assert world.r.hget(f"kc:user:{ana.id}", "group_id") == data
    for aid in (bens, kenjis):  # usage windows come from the next header or fetch; written here for the gate
        world.r.hset(
            f"kc:win:{aid}:5h",
            mapping={
                "used_pct": "10",
                "reset_ms": str(world.now_ms() + 3_600_000),
                "source": "header",
                "observed_ms": str(world.now_ms()),
                "length_s": "18000",
            },
        )
        world.r.sadd(f"kc:acct:{aid}:windows", "5h")
    key = world.key(ana.id)
    assert wait_until(lambda: _chat(key, world.model).status_code == 200, timeout=60)
    fake.reset()
    assert all(_chat(key, world.model).status_code == 200 for _ in range(10))
    assert {r["body"]["model"] for r in fake.requests()} == {kenjis}
