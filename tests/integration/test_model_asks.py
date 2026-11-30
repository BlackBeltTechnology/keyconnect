"""L2 model-based: the ask and gift lifecycle (share-requests) as a state machine, run on real Keycloak and the api
for every relation between asker and owner (docs/testing/scenario-model.md).

Coverage: every transition of MODEL, each reached by the shortest path from "none" (transition coverage, Chow's
switch-0), crossed with the three linked relations (same home group, ask-only membership of the asker, ask-only
membership of the owner); plus the two unlinked relations, where every ask is refused. Each step checks the HTTP
status and then the state the asker sees (state verification after every step). Each path uses a fresh account
and disconnects it at the end, which also closes what is still open (spec "Asks close with their account")."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

import httpx
import pytest
from kcstack import wait_until
from test_ask_across_teams import set_home
from test_sharing_api import Person, account, people
from test_sync_events import admin_client, new_group

ASKED = 20


@dataclass(frozen=True)
class Edge:
    src: str
    event: str
    dst: str
    status: int | None  # HTTP status of the step; None for time passing
    spec: str  # the requirement or scenario that predicts it


# States: none, open, yes (gift active), no (said no, under a day), no_day (over a day ago), expired, closed (account
# disconnected), stopped (owner stopped the gift). The asker's view of the ask in each state:
SEEN = {
    "open": "open",
    "yes": "yes",
    "no": "no",
    "no_day": "no",
    "expired": "expired",
    "closed": "closed",
    "stopped": "yes",
}

MODEL = [
    Edge("none", "ask", "open", 201, "Ask for tokens"),
    Edge("none", "ask_min", "open", 201, "5% is the smallest ask"),
    Edge("none", "ask_biggest", "open", 201, "the biggest gift (50%) is the largest ask"),
    # Rejected by the body schema (amount > 0) before the rules: FastAPI's 422, not the KeyConnect 400 envelope.
    Edge("none", "ask_zero", "none", 422, "below one step"),
    Edge("none", "ask_off_step", "none", 400, "not a 5% step"),
    Edge("none", "ask_over", "none", 400, "over the biggest gift"),
    Edge("none", "ask_long_message", "none", 400, "message over 200 characters"),
    Edge("none", "ask_message_200", "open", 201, "message of exactly 200 characters"),
    Edge("open", "ask", "open", 409, "Duplicate open ask"),
    Edge("open", "answer_by_asker", "open", 404, "only the owner answers"),
    Edge("open", "yes_over_asked", "open", 400, "Gift above what is left / at most the asked amount"),
    Edge("open", "yes_off_step", "open", 400, "amount in steps of 5%"),
    Edge("open", "yes", "yes", 200, "Say yes"),
    Edge("open", "yes_lower", "yes", 200, "The owner MAY lower it before saying yes"),
    Edge("open", "no", "no", 200, "Say no"),
    Edge("open", "wait_7d", "expired", None, "Ask expiry"),
    Edge("open", "disconnect", "closed", 204, "Asks close with their account"),
    Edge("yes", "yes", "yes", 409, "an answered ask can no longer be answered"),
    Edge("yes", "no", "yes", 409, "an answered ask can no longer be answered"),
    Edge("yes", "stop", "stopped", 204, "The owner SHALL be able to stop any gift"),
    Edge("stopped", "stop", "stopped", 404, "a stopped gift is gone"),
    Edge("no", "ask", "no", 409, "Asking again after no: 23 hours"),
    Edge("no", "wait_25h", "no_day", None, "Asking again after no: 25 hours"),
    Edge("no_day", "ask", "open", 201, "Asking again after no: 25 hours"),
    Edge("expired", "yes", "expired", 409, "Old ask: answering it is rejected"),
    Edge("expired", "ask", "open", 201, "Old ask: may ask again"),
    Edge("closed", "yes", "closed", 409, "Account disconnected: answering it is rejected"),
]


def paths(model: list[Edge]) -> list[list[Edge]]:
    """One path per edge: the shortest edge sequence from "none" to its source, then the edge."""
    out_edges: dict[str, list[Edge]] = {}
    for e in model:
        out_edges.setdefault(e.src, []).append(e)
    prefix: dict[str, list[Edge]] = {"none": []}
    q = deque(["none"])
    while q:
        s = q.popleft()
        for e in out_edges.get(s, []):
            if e.dst not in prefix:
                prefix[e.dst] = [*prefix[s], e]
                q.append(e.dst)
    unreachable = {e.src for e in model} - set(prefix)
    assert not unreachable, f"states not reachable from none: {unreachable}"
    return [[*prefix[e.src], e] for e in model]


PATHS = paths(MODEL)
LINKED = ["home", "ask_only_asker", "ask_only_owner"]


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def cast(kc) -> dict[str, tuple[Person, Person]]:
    """(asker, owner) per relation. platform: Priya, Kenji, Ana (home platform, also in design); design: Mei;
    data: Zed (not linked); Olga in platform and design with no home group (suspended)."""
    platform, design, data = new_group(kc, "mdl-p"), new_group(kc, "mdl-d"), new_group(kc, "mdl-x")
    path = kc.get(f"/groups/{platform}").json()["path"]
    priya, kenji, ana = people(kc, platform, "Priya", "Kenji", "Ana")
    (mei,) = people(kc, design, "Mei")
    (zed,) = people(kc, data, "Zed")
    (olga,) = people(kc, platform, "Olga")
    set_home(kc, ana.id, path)
    kc.put(f"/users/{ana.id}/groups/{design}").raise_for_status()
    kc.put(f"/users/{olga.id}/groups/{design}").raise_for_status()
    time.sleep(2)
    assert wait_until(ana.in_group, timeout=20), "Ana keeps platform as home"
    assert wait_until(lambda: olga.req("GET", "/api/app/me").json().get("group_state") == "many", timeout=20)
    return {
        "home": (priya, kenji),
        "ask_only_asker": (ana, mei),
        "ask_only_owner": (mei, ana),
        "unlinked": (zed, kenji),
        "no_home": (olga, kenji),
    }


class Run:
    def __init__(self, asker: Person, owner: Person, clock) -> None:
        self.asker, self.owner, self.clock = asker, owner, clock
        self.acct = account(owner, limit_pct=80)
        self.ask_id: str | None = None
        self.gift_id: str | None = None

    def _ask(self, amount: float, **kw) -> httpx.Response:
        r = self.asker.req("POST", "/api/app/asks", json={"account_id": self.acct, "amount": amount, **kw})
        if r.status_code == 201:
            self.ask_id = r.json()["ask_id"]
        return r

    def _answer(self, who: Person, answer: str, **kw) -> httpx.Response:
        r = who.req("POST", f"/api/app/asks/{self.ask_id}/answer", json={"answer": answer, **kw})
        if r.status_code == 200 and r.json().get("gift"):
            self.gift_id = r.json()["gift"]["gift_id"]
        return r

    def step(self, event: str) -> httpx.Response | None:
        match event:
            case "ask":
                return self._ask(ASKED)
            case "ask_min":
                return self._ask(5)
            case "ask_biggest":
                return self._ask(50)
            case "ask_zero":
                return self._ask(0)
            case "ask_off_step":
                return self._ask(12)
            case "ask_over":
                return self._ask(55)
            case "ask_long_message":
                return self._ask(ASKED, message="x" * 201)
            case "ask_message_200":
                return self._ask(ASKED, message="x" * 200)
            case "answer_by_asker":
                return self._answer(self.asker, "yes")
            case "yes_over_asked":
                return self._answer(self.owner, "yes", amount=ASKED + 5)
            case "yes_off_step":
                return self._answer(self.owner, "yes", amount=12)
            case "yes":
                return self._answer(self.owner, "yes")
            case "yes_lower":
                return self._answer(self.owner, "yes", amount=ASKED - 5)
            case "no":
                return self._answer(self.owner, "no")
            case "stop":
                return self.owner.req("DELETE", f"/api/app/gifts/{self.gift_id}")
            case "disconnect":
                return self.owner.req("DELETE", f"/api/app/accounts/{self.acct}")
            case "wait_7d":
                self.clock.advance(7 * 86400 + 60)
                return None
            case "wait_25h":
                self.clock.advance(25 * 3600)
                return None
        raise AssertionError(event)

    def seen(self) -> str | None:
        """The ask's status as the asker sees it ("You asked")."""
        r = self.asker.req("GET", "/api/app/asks")
        assert r.status_code == 200, r.text
        return next((a["status"] for a in r.json()["outgoing"] if a["ask_id"] == self.ask_id), None)

    def gift_seen(self) -> bool:
        r = self.asker.req("GET", "/api/app/gifts")
        return any(g["gift_id"] == self.gift_id for g in r.json()["received"])

    def close(self) -> None:
        self.owner.req("DELETE", f"/api/app/accounts/{self.acct}")


def test_model_paths_cover_every_transition():
    assert {(e.src, e.event) for p in PATHS for e in p} == {(e.src, e.event) for e in MODEL}
    assert len({e.src for e in MODEL} | {e.dst for e in MODEL}) == 8


@pytest.mark.parametrize("relation", LINKED)
@pytest.mark.parametrize("path", PATHS, ids=[f"{p[-1].src}-{p[-1].event}" for p in PATHS])
def test_ask_lifecycle(cast, clock, relation, path):
    asker, owner = cast[relation]
    run = Run(asker, owner, clock)
    try:
        for i, e in enumerate(path):
            where = f"step {i + 1} {e.src} --{e.event}--> {e.dst} ({e.spec})"
            r = run.step(e.event)
            if e.status is not None:
                assert r is not None and r.status_code == e.status, (
                    f"{where}: {r.status_code if r else None} {r.text if r else ''}"
                )
            if e.dst == "none":
                assert run.ask_id is None, where
                continue
            assert run.seen() == SEEN[e.dst], where
            if e.dst in ("yes", "stopped"):
                assert run.gift_seen() == (e.dst == "yes"), f"{where}: gift in the asker's list"
            if e.event == "yes_lower":
                gifts = asker.req("GET", "/api/app/gifts").json()["received"]
                assert [float(g["amount"]) for g in gifts if g["gift_id"] == run.gift_id] == [ASKED - 5], where
    finally:
        run.close()


@pytest.mark.parametrize("relation, status", [("unlinked", 404), ("no_home", 403)])
def test_unlinked_relations_are_refused(cast, relation, status):
    """Not linked: rejected, the owner not notified; no home group: every group route answers 403."""
    asker, owner = cast[relation]
    acct = account(owner, limit_pct=80)
    try:
        before = len([e for e in owner.events("ask.received") if e["data"]["account_id"] == acct])
        r = asker.req("POST", "/api/app/asks", json={"account_id": acct, "amount": ASKED})
        assert r.status_code == status, r.text
        assert all(
            acct not in str(a) for a in (asker.req("GET", "/api/app/group/accounts").json() if status == 404 else [])
        )
        assert len([e for e in owner.events("ask.received") if e["data"]["account_id"] == acct]) == before
        if status == 403:
            for path in ("/api/app/asks", "/api/app/gifts", "/api/app/queue", "/api/app/group/accounts"):
                assert asker.req("GET", path).status_code == 403, path
    finally:
        owner.req("DELETE", f"/api/app/accounts/{acct}")
