"""L2: membership mirror lost with redis-kc (identity "Model requests use the synced group membership").
WP-sync, task 5.94. Reuses WP-gateway's rehydration helpers (`test_gateway_rehydrate`, `test_sharing_gateway`).
"""

import time

import httpx
import pytest
from test_gateway_rehydrate import _chat, _models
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


def _window(world, aid: str) -> None:
    """Usage windows come from the next header or fetch; written here for the gate (as in 7.62)."""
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


def test_requests_during_membership_rehydration_never_reach_another_group(keycloak, world, fake):
    """X301 (5.94): redis-kc flushed (membership keys lost); requests during and after the api's rehydration ->
    0 routed to "data"'s account in the gap; after `kc:mirror:ready` Ana's requests route to "platform"."""
    platform, data = new_group(keycloak, "rehy-platform"), new_group(keycloak, "rehy-data")
    (ana,) = people(keycloak, platform, "Ana")
    (dan,) = people(keycloak, data, "Dan")
    p = connect(world, ana, "Ana Claude")
    d = connect(world, dan, "Dan Claude")
    for aid in (p, d):
        _models(aid, world.model)
    key = world.key(ana.id)
    fake.reset()
    world.r.flushall()
    deadline, codes = time.monotonic() + 90, []
    while time.monotonic() < deadline and world.r.exists("kc:mirror:ready") != 1:
        codes.append(_chat(key, world.model).status_code)
    assert world.r.exists("kc:mirror:ready") == 1
    assert d not in [r["body"]["model"] for r in fake.requests()], codes
    for aid in (p, d):
        _window(world, aid)

    def served_by_platform() -> bool:
        fake.reset()
        return _chat(key, world.model).status_code == 200 and [r["body"]["model"] for r in fake.requests()] == [p]

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not served_by_platform():
        time.sleep(1)
    assert [r["body"]["model"] for r in fake.requests()] == [p]
