"""WP-desktop L2: the app's event stream (`events::run` in `l2_driver`) against WP-sharing's `/api/app/events`
through `CaptureProxy` (which can block, mute or kill the stream): resume and retention, resync, polling while the
stream is down, group move, a gift ending while the app is away, a 2,000-event backlog, and the 30/60/90-second
heartbeat, poll and silence rules (tasks 12.13, 12.14, 12.21, 12.43, 12.52, 12.53, 12.54, 12.68, 12.74).

Events are `app_events` rows written in the keyconnect-api container (backdated where the scenario needs it), and
the stream is woken through redis-kc like `notify.emit` does. Purging (as the daily job) deletes old rows of the
whole slot, so these tests need their own stack slot.
"""

import json
import subprocess
import threading
import time

import httpx
import pytest
import redis
from desktop_kit import CaptureProxy, Driver, build_driver, sign_in
from kcstack import COMPOSE, REDIS_KC_PORT, ROOT, wait_until
from keyconnect_plugin.events import Channel, publish_payload
from test_sharing_api import Person, account, people
from test_sync_events import admin_client, new_group

PY = """
import asyncio, json, sys
from datetime import UTC, datetime, timedelta
from keyconnect_api.db.models import AppEventRow
from keyconnect_api.identity import store
from keyconnect_api.sharing import notify
op, arg = sys.argv[1], json.loads(sys.argv[2])
async def main():
    async with store.sessions()() as s:
        if op == "emit":
            rows = [AppEventRow(user_id=arg["user"], type=arg["type"], payload={"n": i},
                created_at=datetime.now(UTC) - timedelta(seconds=age)) for i, age in enumerate(arg["ages_s"])]
            s.add_all(rows)
            await s.flush()
            out = [r.id for r in rows]
        else:
            out = await notify.purge(s, datetime.now(UTC) + timedelta(seconds=arg["ahead_s"]))
        await s.commit()
    print(json.dumps(out))
asyncio.run(main())
"""
DAY = 86400
FAST = {"silence_ms": 40_000, "poll_ms": 2000, "tick_ms": 100}  # faster polls; silence above the 30 s heartbeat


def _py(op: str, **arg) -> list[int] | int:
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", PY, op, json.dumps(arg)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def emit(user: str, ages_s: list[float], type_: str = "ask.closed") -> list[int]:
    """Rows for `user` created `ages_s` ago; wakes the user's streams. Returns the ids."""
    ids = _py("emit", user=user, type=type_, ages_s=ages_s)
    assert isinstance(ids, list)
    redis.Redis(port=REDIS_KC_PORT).publish(Channel.APP_EVENTS, publish_payload(user_id=user, event_id=ids[-1]))
    return ids


def purge(ahead_s: float = 0) -> None:
    """The daily retention job, as if run `ahead_s` from now."""
    _py("purge", ahead_s=ahead_s)


class Sse:
    """Collects the driver's `{"event": "sse"}` lines in the background."""

    def __init__(self, d: Driver):
        self.out: list[dict] = []
        self.d = d
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        while self.d.proc.poll() is None:
            try:
                ev = self.d.event(timeout=1)
            except Exception:
                continue
            if ev.get("event") == "sse":
                self.out.append(ev)

    def ids(self, type_: str = "ask.closed") -> list[int]:
        return [e["id"] for e in self.out if e["kind"] == "event" and e["type"] == type_]

    def kinds(self) -> list[str]:
        return [e["kind"] for e in self.out if e["kind"] != "footer"]


@pytest.fixture(scope="module")
def keycloak(stack) -> httpx.Client:
    build_driver()
    return admin_client(stack)


@pytest.fixture
def opened():
    """`open_app(person, **timing)`: a signed-in app on its own proxy with the event stream running."""
    made: list[tuple[Driver, CaptureProxy]] = []

    def open_app(p: Person, last_id: int, **timing) -> tuple[Driver, CaptureProxy, Sse]:
        server, d = CaptureProxy(), Driver()
        made.append((d, server))
        assert sign_in(d, server, (p.id, p.username, p.password))["answer"] == {"ok": True}
        sse = Sse(d)
        assert d.send("events", last_id=last_id, **timing) == {"ok": True}
        return d, server, sse

    yield open_app
    for d, s in made:
        d.close()
        s.down()


def last_event_ids(server: CaptureProxy) -> list[str]:
    return [next((v for k, v in r["headers"].items() if k.lower() == "last-event-id"), "") for r in server.streams()]


def test_resume_inside_the_14_days(keycloak, opened):
    """12.13 (E448): events 41 at T-14d+1h and 42 at T-13d, the app's last id 40; reconnect with `Last-Event-ID: 40`
    at T: the app gets 41 and 42 in order, each once."""
    (ana,) = people(keycloak, new_group(keycloak, "dev"), "Ana")
    e40, e41, e42 = emit(ana.id, [14 * DAY + 3600, 14 * DAY - 3600, 13 * DAY])
    purge()
    _, server, sse = opened(ana, e40, **FAST)
    assert wait_until(lambda: sse.ids() == [e41, e42], timeout=15), sse.out
    time.sleep(3)
    assert sse.ids() == [e41, e42] and "resync" not in sse.kinds()
    assert last_event_ids(server)[0] == str(e40)


def test_resync_after_the_14_days(keycloak, opened):
    """12.74 (X446): the app's last id is older than 14 days and the server changed meanwhile: the server sends
    `resync`; the app reloads accounts, gifts, queue and asks (the shell's `reload` -> `kc://refresh`)."""
    ana, ben = people(keycloak, new_group(keycloak, "dev"), "Ana", "Ben")
    old, _ = emit(ana.id, [0, 0])  # the app saw `old`; the next one is purged unseen
    purge(ahead_s=30 * DAY)  # also rows other tests wrote under a moved test clock
    acct = account(ben, label="Claude Max")
    assert ana.ask(acct, 10).status_code == 201  # state changed while the app was away
    emit(ana.id, [0])
    d, _, sse = opened(ana, old, **FAST)
    assert wait_until(lambda: "resync" in sse.kinds(), timeout=15), sse.out
    asks = d.send("call", method="GET", path="/api/app/asks")["body"]
    assert [a["account_id"] for a in asks["outgoing"]] == [acct]
    for path in ("/api/app/accounts", "/api/app/gifts", "/api/app/queue"):
        assert d.send("call", method="GET", path=path).get("ok") is True


def test_polls_while_the_stream_is_down_then_resumes(keycloak, opened):
    """12.68 (X408): the proxy kills the stream after event 50; 3 events are created while it is down: polling
    delivers 51-53; when the stream returns the app resumes with `Last-Event-ID` 53 and processes each once."""
    (ana,) = people(keycloak, new_group(keycloak, "dev"), "Ana")
    (base,) = emit(ana.id, [0])
    _, server, sse = opened(ana, base, **FAST)
    assert wait_until(lambda: len(server.streams()) == 1 and sse.kinds() == [], timeout=10)
    time.sleep(1)
    (e50,) = emit(ana.id, [0])
    assert wait_until(lambda: sse.ids() == [e50], timeout=10), sse.out
    server.sse_block = True
    server.sse_kill()
    later = emit(ana.id, [0, 0, 0])
    assert wait_until(lambda: sse.ids() == [e50, *later], timeout=20), sse.out
    assert [p for p in server.polls() if f"since={e50}" in p["path"]]
    server.sse_block = False
    assert wait_until(lambda: str(later[-1]) in last_event_ids(server), timeout=20), last_event_ids(server)
    time.sleep(3)
    assert sse.ids() == [e50, *later]


def test_group_move_closes_the_stream_and_the_app_reloads(keycloak, opened):
    """12.14 (E449): Ana streams in "platform"; the admin moves her to "data": within 5 minutes the server closes
    the stream; the app stays signed in, reloads, and its next call lists "data" accounts only."""
    platform, data = new_group(keycloak, "dev-platform"), new_group(keycloak, "dev-data")
    ana, ben = people(keycloak, platform, "Ana", "Ben")
    (dan,) = people(keycloak, data, "Dan")
    ben_acct, dan_acct = account(ben, label="Ben Claude"), account(dan, label="Dan Claude")
    (base,) = emit(ana.id, [0])
    d, server, sse = opened(ana, base)
    askable = d.send("call", method="GET", path="/api/app/group/accounts")["body"]
    assert [a["account_id"] for a in askable] == [ben_acct]
    keycloak.delete(f"/users/{ana.id}/groups/{platform}").raise_for_status()
    keycloak.put(f"/users/{ana.id}/groups/{data}").raise_for_status()
    t0 = time.monotonic()
    assert wait_until(lambda: "resync" in sse.kinds(), timeout=310, interval=1), sse.out
    assert time.monotonic() - t0 < 300
    assert "signed_out" not in sse.kinds()
    assert wait_until(lambda: len(server.streams()) >= 2, timeout=30)  # reconnected
    askable = d.send("call", method="GET", path="/api/app/group/accounts")["body"]
    assert [a["account_id"] for a in askable] == [dan_acct]


def test_gift_ended_while_away(keycloak, opened, clock):
    """12.21 (E459): a 1-day gift from Ana; the app is away; 1 minute before the end it is still in the queue; after
    the end the app reconnects: the gift is gone from the queue and its `gift.ended` arrives once (the view's
    "Ana's gift on Claude Max ended. It left your queue.")."""
    ana, tomas = people(keycloak, new_group(keycloak, "dev"), "Ana", "Tomas")
    acct = account(ana, label="Claude Max", sharing=False)
    r = tomas.req("POST", "/api/app/asks", json={"account_id": acct, "amount": 10, "duration": "1d"})
    assert r.status_code == 201, r.text
    gift = ana.answer(r.json()["ask_id"], amount=10).json()["gift"]["gift_id"]
    last = max([e["id"] for e in tomas.events()], default=0)

    def queued() -> list[str | None]:
        return [i["gift_id"] for i in tomas.req("GET", "/api/app/queue").json()["items"]]

    clock.advance(DAY - 60)
    assert gift in queued()
    clock.advance(3600)
    assert wait_until(lambda: gift not in queued(), timeout=90, interval=2)
    d, _, sse = opened(tomas, last, **FAST)
    assert wait_until(lambda: sse.ids("gift.ended"), timeout=15), sse.out
    time.sleep(3)
    ended = [e for e in sse.out if e.get("type") == "gift.ended"]
    assert len(ended) == 1 and ended[0]["data"]["gift_id"] == gift
    q = d.send("call", method="GET", path="/api/app/queue")["body"]
    assert gift not in [i["gift_id"] for i in q["items"]]


def test_two_thousand_events_after_three_days_asleep(keycloak, opened):
    """12.53 (P405): 2,000 events created over 3 days while the app sleeps; after reconnecting with `Last-Event-ID`
    every event arrives exactly once, in id order, without gaps."""
    (ana,) = people(keycloak, new_group(keycloak, "dev"), "Ana")
    (base,) = emit(ana.id, [3 * DAY + 60])
    ids = emit(ana.id, [3 * DAY - i * (3 * DAY / 2000) for i in range(2000)])
    _, _, sse = opened(ana, base, **FAST)
    assert wait_until(lambda: len(sse.ids()) >= 2000, timeout=240, interval=1), len(sse.ids())
    time.sleep(2)
    assert sse.ids() == ids


def test_heartbeat_poll_and_silence_rules_over_ten_minutes(keycloak, opened):
    """Real 30/60/90-second timing, four apps side by side for 12 minutes:
    12.43 (E4004): heartbeats dropped for 89 s -> 0 polls; dropped for 91 s -> the first
    `/api/app/events?since=<last id>` call and reconnect attempts start.
    12.54 (P406): an idle open stream gets a heartbeat every 30 s (19 to 21 in 10 min) and the app makes 0 polls.
    12.52 (P404): the stream blocked at the proxy for 10 min -> a poll every 60 s (10 or 11); polling stops within
    one interval after the stream returns."""
    (ana,) = people(keycloak, new_group(keycloak, "dev"), "Ana")
    (base,) = emit(ana.id, [0])
    _, mute89, _ = opened(ana, base)
    _, mute91, _ = opened(ana, base)
    _, idle, _ = opened(ana, base)
    blocked_srv = CaptureProxy()
    blocked_srv.sse_block = True
    d = Driver()
    try:
        assert sign_in(d, blocked_srv, (ana.id, ana.username, ana.password))["answer"] == {"ok": True}
        assert wait_until(lambda: all(len(s.streams()) == 1 for s in (mute89, mute91, idle)), timeout=10)
        assert d.send("events", last_id=base) == {"ok": True}
        t0 = time.monotonic()
        idle.heartbeats = 0
        mute89.sse_mute(89)  # the last heartbeat goes through, the next ones are dropped
        mute91.sse_mute(91)
        time.sleep(100)
        assert mute89.polls() == [] and len(mute89.streams()) == 1
        first = [p for p in mute91.polls() if p["path"] == f"/api/app/events?since={base}"]
        assert first and 89.5 <= first[0]["t"] - t0 <= 93, [p["t"] - t0 for p in mute91.polls()]
        assert wait_until(lambda: len(mute91.streams()) >= 2, timeout=10)  # reconnect attempt
        time.sleep(600 - (time.monotonic() - t0))
        assert 19 <= idle.heartbeats <= 21 and idle.polls() == [], idle.heartbeats
        assert len(blocked_srv.polls()) in (10, 11), len(blocked_srv.polls())
        blocked_srv.sse_block = False
        back = time.monotonic()
        assert wait_until(lambda: any(r["t"] > back for r in blocked_srv.streams()), timeout=65)
        settled = time.monotonic()
        time.sleep(120)
        assert [p for p in blocked_srv.polls() if p["t"] > settled] == []
        assert settled - back <= 61
    finally:
        d.close()
        blocked_srv.down()
