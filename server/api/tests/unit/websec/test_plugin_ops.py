"""Plugin Operations and access pages (admin-plugin "Requests page", "Keys page", "Models page", "Health page",
"Health diagnostics are safe to show", "Health checks run in the background", "Audit log viewer"; tasks 6.9, 8.4)."""

import datetime as dt
import json
import uuid

import pytest
from keyconnect_api.db import models
from keyconnect_api.plugin import health
from sqlalchemy import select


@pytest.fixture
async def boss(ws, db, client, keycloak, msvc, pl):
    await pl.person(db, "u-boss", "g-platform", "Ben Okafor", admin=True)
    await pl.person(db, "u-bob", "g-platform", "Bob Lindqvist")
    await pl.person(db, "u-sofia", "g-design", "Sofia Brandt")
    return await pl.login(client, keycloak)


async def request_event(db, uid, group, **kw):
    async with db() as s:
        s.add(
            models.RequestEventRow(
                request_id=uuid.uuid4().hex,
                ts=kw.pop("ts", dt.datetime.now(dt.UTC)),
                user_id=uid,
                group_id=group,
                source=kw.pop("source", "own"),
                model=kw.pop("model", "anthropic/claude-sonnet-4-5"),
                dialect="anthropic",
                status_class=kw.pop("status_class", "success"),
                origin=kw.pop("origin", "none"),
                http_status=kw.pop("http_status", 200),
                **kw,
            )
        )
        await s.commit()


async def test_requests_lists_moved_and_refused_searchable(db, boss):
    """Scenario "Why was I refused": last 7 days, moved or refused, search by person or group; lost is 0."""
    await request_event(
        db,
        "u-bob",
        "g-platform",
        status_class="keyconnect_no_room",
        http_status=429,
        error_type="keyconnect_no_room",
        origin="gateway",
    )
    await request_event(db, "u-sofia", "g-design", failover=True)
    await request_event(db, "u-sofia", "g-design")  # plain success: not listed
    await request_event(
        db,
        "u-bob",
        "g-platform",
        status_class="keyconnect_no_room",
        http_status=429,
        ts=dt.datetime.now(dt.UTC) - dt.timedelta(days=8),
    )
    r = (await boss.get("/requests")).json()
    assert r["counts"] == {"moved": 1, "refused": 1, "lost": 0}
    assert {x["kind"] for x in r["rows"]} == {"moved", "refused"}
    bob = (await boss.get("/requests", params={"q": "bob"})).json()["rows"]
    assert len(bob) == 1 and bob[0]["user"]["name"] == "Bob Lindqvist" and bob[0]["kind"] == "refused"
    assert bob[0]["what"] == "Refused: every account at its limit for others"
    design = (await boss.get("/requests", params={"q": "design"})).json()["rows"]
    assert [x["kind"] for x in design] == ["moved"]
    assert len((await boss.get("/requests", params={"kind": "refused"})).json()["rows"]) == 1


async def test_keys_listed_and_revoked_like_self_revoke(db, boss, msvc):
    """Scenario "Leaked key": blocked on every server (LiteLLM block + cache bust), owner notified, audited."""
    async with db() as s:
        k = models.ApiKey(user_id="u-sofia", group_id="g-design", name="laptop", prefix="sk-kc-Ab", token_hash="h1")
        s.add(k)
        await s.commit()
        kid = k.id
    listed = (await boss.get("/keys")).json()
    assert listed == [
        {
            "id": str(kid),
            "name": "laptop",
            "prefix": "sk-kc-Ab",
            "status": "active",
            "last_used_at": None,
            "owner": {"user_id": "u-sofia", "name": "Sofia Brandt"},
            "group": {"id": "g-design", "name": "design"},
            "created_at": listed[0]["created_at"],
        }
    ]
    assert (await boss.send("POST", f"/keys/{kid}/revoke")).status_code == 200
    async with db() as s:
        assert (await s.get(models.ApiKey, kid)).status == "revoked"
        ev = [e.type for e in (await s.execute(select(models.AppEventRow))).scalars()]
        row = (await s.execute(select(models.AuditEvent).where(models.AuditEvent.action == "key.revoke"))).scalar_one()
    assert "key.revoked" in ev and row.source == "LiteLLM plugin"
    assert ("POST", "/key/block") in [(m, p) for m, p, _ in msvc.calls]
    assert (await boss.get("/keys")).json() == []


async def test_models_and_short_names(db, boss, pl, redis):
    """Scenarios "Short name added" and "Short name across providers refused"."""
    await pl.account(db, "u-bob", "g-platform", "Claude Max", models=["anthropic/claude-opus-4-1"])
    m = (await boss.get("/models")).json()
    (row,) = m["models"]
    assert row["id"] == "anthropic/claude-opus-4-1" and row["groups"] == [{"id": "g-platform", "name": "platform"}]
    r = await boss.send("PUT", "/short-names/opus", {"target": "anthropic/claude-opus-4-1"})
    assert r.status_code == 200
    assert json.loads(await redis.get("kc:cfg:short_names")) == {"opus": "anthropic/claude-opus-4-1"}
    short = (await boss.get("/models")).json()["short_names"]
    assert short == [{"name": "opus", "target": "anthropic/claude-opus-4-1"}]
    bad = await boss.send("PUT", "/short-names/opus", {"target": "openai/gpt-5"})
    assert bad.status_code == 400 and bad.json()["error"]["message"] == "A short name can't switch provider."
    unknown = await boss.send("PUT", "/short-names/x", {"target": "anthropic/nope"})
    assert unknown.status_code == 400
    async with db() as s:
        acts = [a.action for a in (await s.execute(select(models.AuditEvent))).scalars()]
    assert "short_name.set" in acts
    assert (await boss.send("DELETE", "/short-names/opus")).status_code == 200
    assert json.loads(await redis.get("kc:cfg:short_names")) == {}


async def test_health_shows_stored_results_only(db, boss, redis, monkeypatch):
    """Scenario "Page opened repeatedly": the page reads the last background result; no probe per request."""
    calls = []

    async def fake_run(rt):
        calls.append(1)
        return [
            health.Result(
                "redis",
                "Redis",
                "issue",
                "not reachable since 10:42",
                "unreachable",
                None,
                None,
                "2026-01-01T10:42:00Z",
                "c0ffee",
            )
        ]

    monkeypatch.setattr(health, "probe_all", fake_run)
    await health.tick(__import__("keyconnect_api.security.runtime", fromlist=["get"]).get())
    for _ in range(20):
        r = await boss.get("/health")
    assert r.status_code == 200 and len(calls) == 1
    (row,) = [c for c in r.json()["checks"] if c["id"] == "redis"]
    assert row["status"] == "issue" and row["code"] == "unreachable" and row["correlation_id"] == "c0ffee"


async def test_health_diagnostics_never_carry_raw_errors(rt, monkeypatch, caplog):
    """Scenario "Database error with a password": the page gets `unreachable` and a correlation id only."""
    secret = "postgresql://kc:hunter2@db.internal:5432/kc"

    async def boom(_rt):
        raise OSError(f"could not connect: {secret}")

    monkeypatch.setitem(health.PROBES, "postgres", ("Postgres", boom))
    results = await health.probe_all(rt)
    pg = next(r for r in results if r.id == "postgres")
    assert pg.status == "issue" and pg.code == "unreachable" and pg.correlation_id
    assert secret not in json.dumps([r.__dict__ for r in results])
    assert "hunter2" not in caplog.text  # the server log is redacted too


async def test_health_lists_refused_litellm_edits(db, rt):
    """Scenario "Refused LiteLLM edit listed"."""
    async with db() as s:
        s.add(
            models.AuditEvent(
                actor="u-boss",
                action="gate.refused",
                source="litellm-admin",
                after={"method": "POST", "path": "/key/update"},
            )
        )
        await s.commit()
    r = await health.refused_edits(rt)
    assert r.status == "issue" and r.code == "drift"
    assert [(d["who"], d["method"], d["path"]) for d in r.details] == [("u-boss", "POST", "/key/update")]


async def test_audit_log_filters(db, boss):
    """Scenarios "Who changed the order", "Refused attempt listed"."""
    async with db() as s:
        s.add(
            models.AuditEvent(
                actor="u-bob",
                action="group.rules",
                source="web (group admin)",
                group_id="g-platform",
                before={"spareOrder": [{"key": "reset", "dir": "asc"}]},
                after={"spareOrder": [{"key": "headroom", "dir": "desc"}]},
            )
        )
        s.add(
            models.AuditEvent(
                actor="u-sofia", action="invite_link.revoke.refused", source="web (group admin)", group_id="g-design"
            )
        )
        await s.commit()
    rows = (await boss.get("/audit", params={"group": "g-platform"})).json()["rows"]
    assert [r["action"] for r in rows] == ["group.rules"] and rows[0]["who"] == "Bob Lindqvist"
    assert rows[0]["outcome"] == "done" and rows[0]["before"] and rows[0]["after"]
    refused = (await boss.get("/audit", params={"outcome": "refused"})).json()["rows"]
    assert [r["action"] for r in refused] == ["invite_link.revoke.refused"]
    assert (await boss.get("/audit", params={"q": "sofia"})).json()["rows"][0]["who"] == "Sofia Brandt"
