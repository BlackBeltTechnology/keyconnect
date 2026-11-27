"""L2: the queue lists the spare tokens' accounts with the group's room, and running low reaches the app events once
per window (share-requests "The queue lists the spare tokens' accounts", "The queue reports running low"). ask-in-app
task 1.5. People are real Keycloak users; accounts are rows plus their redis-kc copy (see test_sharing_gateway)."""

import subprocess

import httpx
import pytest
from kcstack import COMPOSE, ROOT
from test_sharing_api import people
from test_sharing_gateway import World, connect
from test_sync_events import admin_client, new_group


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture
def world(litellm_admin):
    w = World(litellm_admin["a"])
    yield w
    w.close()


def sweep() -> None:
    code = "import asyncio; from keyconnect_api.sharing import sweep; print(asyncio.run(sweep.tick()))"
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr[-2000:]


def test_bob_sees_bens_shared_account_with_the_group_room(keycloak, world):
    ben, bob = people(keycloak, new_group(keycloak, "spare"), "Ben", "Bob")
    claude1 = connect(world, ben, "Claude1", used_pct=16.0)  # limit 60 in redis-kc: 44% left for the group
    q = bob.req("GET", "/api/app/queue").json()
    assert [i["kind"] for i in q["items"]] == ["spare"]
    assert [(s["account_id"], s["label"], s["owner"]["name"], s["left_pct"]) for s in q["spare"]] == [
        (claude1, "Claude1", "Ben Sharing", 44.0)
    ]
    assert q["low"] is None
    assert ben.req("GET", "/api/app/queue").json()["spare"] == []  # his own account is not in his spare tokens


def test_running_low_is_one_event_per_window(keycloak, world):
    ben, bob = people(keycloak, new_group(keycloak, "spare"), "Ben", "Bob")
    max20 = connect(world, ben, "Claude Max", sharing=False, used_pct=20.0)
    ask = bob.ask(max20, 20)
    assert ask.status_code == 201, ask.text
    gift = ben.answer(ask.json()["ask_id"], amount=20).json()["gift"]
    reset = world.r.hget(f"kc:win:{max20}:5h", "reset_ms")
    attr = f"kc:attr:{max20}:5h:{reset}"
    world._redis_keys.add(attr)
    world.r.hset(attr, f"gift:{gift['gift_id']}", 8.0)  # 12% left
    sweep()
    world.r.hset(attr, f"gift:{gift['gift_id']}", 12.0)  # 8% left, same window
    sweep()
    low = bob.events("queue.low")
    assert [(e["data"]["left_pct"], e["data"]["window_label"]) for e in low] == [(12, "5-hour window")]
    assert bob.req("GET", "/api/app/queue").json()["low"]["left_pct"] == 8
