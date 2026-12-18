"""L2: ask across teams on real Keycloak (identity "Home group and ask-only groups", share-requests "Asks and gifts
across ask-only groups", quota "Who the gate may serve"). ask-in-app task 1.9.

Ana's home is "platform"; she is also an ask-only member of "design" (KeyConnect records): she keeps her keys,
asks Kenji of design for a gift, and her request is served by Kenji's account within it; design's spare tokens are never
hers. Leaving design ends only that gift; removing her home group suspends her."""

import httpx
import kcmembership as members
import pytest
from kcstack import wait_until
from test_sharing_api import people
from test_sharing_gateway import World, chat, connect, served, served_by
from test_sync_events import admin_client, new_group


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture
def world(litellm_admin):
    w = World(litellm_admin["a"])
    yield w
    w.close()


def gift_status(person, gift_id: str) -> str | None:
    rows = person.req("GET", "/api/app/gifts").json()
    return next((g["status"] for g in rows["received"] + rows["given"] if g["gift_id"] == gift_id), None)


def test_ask_only_group_end_to_end(keycloak, world, fake):
    platform, design = new_group(keycloak, "aat-p"), new_group(keycloak, "aat-d")
    (ana,) = people(keycloak, platform, "Ana")
    kenji, mei = people(keycloak, design, "Kenji", "Mei")
    gpt = connect(world, kenji, "GPT Team", sharing=False)
    design_spare = connect(world, mei, "Design Spare", sharing=True)
    key = world.key(ana.id)

    members.cli("ask-add", ana.id, design)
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
    members.cli("ask-remove", ana.id, design)
    assert wait_until(lambda: gift_status(ana, gift["gift_id"]) is None, timeout=20), "gift ended"
    assert ana.in_group()
    fake.reset()
    assert chat(key, world.model).status_code in (404, 429)
    assert gpt not in served(fake)

    # home group removed: suspended
    members.home(ana.id, None)
    assert wait_until(lambda: not ana.in_group(), timeout=20), "suspended without a home group"
