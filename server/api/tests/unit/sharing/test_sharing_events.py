"""L1: the app events outbox (frozen `notify.emit`) and `/api/app/events` (JSON poll and SSE stream)."""

import asyncio
import json

from keyconnect_api.db.models import AppEventRow, Device
from keyconnect_api.routes.app import events as events_route
from keyconnect_api.sharing import hooks, notify
from keyconnect_plugin.events import AppEventType, Channel
from sqlalchemy import delete, select


async def test_emit_inserts_dedupes_and_publishes_after_commit(deps):
    p = deps.redis.pubsub()
    await p.subscribe(Channel.APP_EVENTS)
    await p.get_message(timeout=0.1)
    async with deps.sessions() as s:
        eid = await notify.emit(s, "ben", AppEventType.LOGIN_NEEDED, {"account_id": "a1"}, dedupe_key="x:1")
        assert isinstance(eid, int)
        assert await notify.emit(s, "ben", AppEventType.LOGIN_NEEDED, {"account_id": "a1"}, dedupe_key="x:1") is None
        assert await p.get_message(ignore_subscribe_messages=True, timeout=0.05) is None  # not before commit
        await s.commit()
        await hooks.settle(s)
    msg = await p.get_message(ignore_subscribe_messages=True, timeout=1)
    assert json.loads(msg["data"]) == {"event_id": eid, "user_id": "ben"}
    async with deps.sessions() as s:
        rows = list((await s.execute(select(AppEventRow))).scalars())
    assert [(r.user_id, r.type, r.payload) for r in rows] == [("ben", "login.needed", {"account_id": "a1"})]


async def test_emit_rolled_back_publishes_nothing(deps):
    p = deps.redis.pubsub()
    await p.subscribe(Channel.APP_EVENTS)
    await p.get_message(timeout=0.1)
    async with deps.sessions() as s:
        await notify.emit(s, "ben", AppEventType.RESYNC, {})
        await s.rollback()
    await hooks.drain()
    assert await p.get_message(ignore_subscribe_messages=True, timeout=0.1) is None


async def _emit(deps, user, n=1):
    ids = []
    async with deps.sessions() as s:
        for i in range(n):
            ids.append(await notify.emit(s, user, AppEventType.QUEUE_CHANGED, {"n": i}))
        await s.commit()
    return ids


async def test_poll_since_returns_only_own_newer_events(deps, api):
    ben = await _emit(deps, "ben", 3)
    await _emit(deps, "priya", 2)
    api.as_("ben")
    r = await api.get("/api/app/events", params={"since": ben[0]})
    assert r.status_code == 200
    body = r.json()
    assert body["resync"] is False
    assert [e["id"] for e in body["events"]] == ben[1:]
    assert body["events"][0]["type"] == "queue.changed" and body["events"][0]["data"] == {"n": 1}


async def test_poll_resync_when_resume_id_was_purged(deps, api):
    ids = await _emit(deps, "ben", 4)
    async with deps.sessions() as s:
        await s.execute(delete(AppEventRow).where(AppEventRow.id <= ids[1]))
        await s.commit()
    api.as_("ben")
    old = (await api.get("/api/app/events", params={"since": ids[0]})).json()
    assert old["resync"] is True
    kept = (await api.get("/api/app/events", params={"since": ids[1]})).json()
    assert kept["resync"] is False and [e["id"] for e in kept["events"]] == ids[2:]


class _Req:
    def __init__(self) -> None:
        self.gone = False

    async def is_disconnected(self) -> bool:
        return self.gone


async def _frames(gen, n, timeout=3.0):
    out = []
    for _ in range(n):
        out.append(await asyncio.wait_for(gen.__anext__(), timeout))
    return out


def _who(user="ben", sid=None):
    from keyconnect_api.auth import Principal

    return Principal(user, "g-platform", "one", False, "app", sid)


async def test_sse_replays_after_last_event_id_then_streams_live(deps):
    ids = await _emit(deps, "ben", 3)
    gen = events_route._stream(_Req(), _who(), ids[0], False)
    first = await _frames(gen, 2)
    assert [f.split("\n")[0] for f in first] == [f"id: {ids[1]}", f"id: {ids[2]}"]
    assert "event: queue.changed" in first[0] and 'data: {"n":1}' in first[0]
    live = (await _emit(deps, "ben"))[0]
    await _emit(deps, "priya")
    (frame,) = await _frames(gen, 1)
    assert frame.startswith(f"id: {live}\n")
    await gen.aclose()


async def test_sse_heartbeat_and_resync_frame(deps, monkeypatch):
    monkeypatch.setitem(events_route.TIMING, "heartbeat_s", 0.2)
    gen = events_route._stream(_Req(), _who(), 7, True)
    first, beat = await _frames(gen, 2)
    assert first.startswith("id: 7\nevent: resync\n")
    assert beat == ": keepalive\n\n"
    await gen.aclose()


async def test_sse_closes_on_revoked_device(deps, monkeypatch):
    async def resolve(user_id, kind, session_id, db=None):
        return _who(user_id, session_id)

    monkeypatch.setattr(events_route, "resolve", resolve)
    monkeypatch.setitem(events_route.TIMING, "recheck_s", 0.2)
    async with deps.sessions() as s:
        s.add(Device(user_id="ben", keycloak_session_id="sid-1", label="Mac"))
        await s.commit()
    gen = events_route._stream(_Req(), _who(sid="sid-1"), 0, False)
    task = asyncio.ensure_future(gen.__anext__())
    await asyncio.sleep(0.3)
    assert not task.done()  # still valid: nothing sent yet
    async with deps.sessions() as s:
        d = (await s.execute(select(Device))).scalar_one()
        from datetime import UTC, datetime

        d.revoked_at = datetime.now(UTC)
        await s.commit()
    frame = await asyncio.wait_for(task, 3)
    assert "event: session.revoked" in frame
    assert await anext(gen, None) is None


async def test_sse_closes_on_group_move(deps, monkeypatch):
    async def resolve(user_id, kind, session_id, db=None):
        from keyconnect_api.auth import Principal

        return Principal(user_id, "g-data", "one", False, "app", session_id)

    monkeypatch.setattr(events_route, "resolve", resolve)
    gen = events_route._stream(_Req(), _who(), 0, False)
    task = asyncio.ensure_future(gen.__anext__())
    await asyncio.sleep(0.1)
    await deps.redis.publish(Channel.SESSIONS, json.dumps({"user_id": "ben", "reason": "membership"}))
    frame = await asyncio.wait_for(task, 3)
    assert "event: session.revoked" in frame
