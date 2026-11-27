"""L2: ask across teams on real Keycloak (identity "Home group and ask-only groups", share-requests "Asks and gifts
across ask-only groups", quota "Who the gate may serve"). ask-in-app task 1.9.

Ana's home is "platform"; she is also a member of "design" with `keyconnect.homeGroup` = platform: she keeps her keys,
asks Kenji of design for a gift, and her request is served by Kenji's account within it; design's spare tokens are never
hers. Leaving design ends only that gift; dropping the attribute with two groups suspends her."""

import time

import httpx
import pytest
from kcstack import wait_until
from test_sharing_api import people
from test_sharing_gateway import World, chat, connect, served, served_by
from test_sync_events import admin_client, new_group

ATTR = "keyconnect.homeGroup"


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture
def world(litellm_admin):
    w = World(litellm_admin["a"])
    yield w
    w.close()


def set_home(kc: httpx.Client, user_id: str, path: str | None) -> None:
    rep = kc.get(f"/users/{user_id}").json()
    attrs = rep.get("attributes") or {}
    if path is None:
        attrs.pop(ATTR, None)
    else:
        attrs[ATTR] = [path]
    rep["attributes"] = attrs
    kc.put(f"/users/{user_id}", json=rep).raise_for_status()
    assert (kc.get(f"/users/{user_id}").json().get("attributes") or {}).get(ATTR) == ([path] if path else None)


def gift_status(person, gift_id: str) -> str | None:
    rows = person.req("GET", "/api/app/gifts").json()
    return next((g["status"] for g in rows["received"] + rows["given"] if g["gift_id"] == gift_id), None)


def test_ask_only_group_end_to_end(keycloak, world, fake):
    platform, design = new_group(keycloak, "aat-p"), new_group(keycloak, "aat-d")
    path = keycloak.get(f"/groups/{platform}").json()["path"]
    (ana,) = people(keycloak, platform, "Ana")
    kenji, mei = people(keycloak, design, "Kenji", "Mei")
    gpt = connect(world, kenji, "GPT Team", sharing=False)
    design_spare = connect(world, mei, "Design Spare", sharing=True)
    key = world.key(ana.id)

    set_home(keycloak, ana.id, path)
    keycloak.put(f"/users/{ana.id}/groups/{design}").raise_for_status()
    time.sleep(2)
    assert wait_until(ana.in_group, timeout=20), "home group kept"
    assert [a["label"] for a in ana.req("GET", "/api/app/group/accounts").json()] == ["GPT Team", "Design Spare"]

    # never design's spare tokens: Ana's own group serves nothing
    fake.reset()
    assert chat(key, world.model).status_code == 404
    assert design_spare not in served(fake)

    ask = ana.ask(gpt, 10)
    assert ask.status_code == 201, ask.text
    gift = kenji.answer(ask.json()["ask_id"], amount=10).json()["gift"]
    assert wait_until(lambda: served_by(fake, key, world.model, gpt), timeout=30)

    # leaving design ends that gift only; Ana keeps her keys
    keycloak.delete(f"/users/{ana.id}/groups/{design}").raise_for_status()
    assert wait_until(lambda: gift_status(ana, gift["gift_id"]) is None, timeout=20), "gift ended"
    assert ana.in_group()
    fake.reset()
    assert chat(key, world.model).status_code in (404, 429)
    assert gpt not in served(fake)

    # two groups without a home: suspended
    keycloak.put(f"/users/{ana.id}/groups/{design}").raise_for_status()
    set_home(keycloak, ana.id, None)
    assert wait_until(lambda: not ana.in_group(), timeout=20), "suspended without a home group"
