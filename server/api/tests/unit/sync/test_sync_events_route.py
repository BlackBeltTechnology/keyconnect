"""L1: `/internal/keycloak-events` (identity: signed events only; an event only triggers a re-read)."""

import json

import pytest
from fastapi.testclient import TestClient
from keyconnect_api.app import create_app
from keyconnect_api.identity import service, signature

SECRET = "K1-events-secret"


class Recorder:
    def __init__(self):
        self.users: list[str] = []
        self.group_syncs = 0
        self.group_users: list[str] = []
        self.actors: list[str | None] = []

    async def user(self, user_id, source="keycloak", actor=None):
        self.users.append(user_id)
        self.actors.append(actor)

    async def groups(self, report=None, actor=None):
        self.group_syncs += 1
        self.actors.append(actor)

    async def group_members_resync(self, group_id, actor=None):
        self.group_users.append(group_id)
        self.actors.append(actor)


@pytest.fixture
def rec(monkeypatch):
    monkeypatch.setenv("KEYCONNECT_EVENTS_HMAC_SECRET", SECRET)
    r = Recorder()
    service.set_sync(r)  # type: ignore[arg-type]
    yield r
    service.set_sync(None)


def _post(body: dict, sig: str | None):
    raw = json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if sig is not None:
        headers[signature.HEADER] = sig
    return TestClient(create_app()).post("/internal/keycloak-events", content=raw, headers=headers)


EVENT = {"type": "group_membership", "realm": "keyconnect", "time_ms": 1, "user_id": "ana", "group_id": "G2"}


def test_signed_event_rereads_the_user(rec):
    raw = json.dumps(EVENT).encode()
    r = _post(EVENT, signature.sign(SECRET.encode(), raw))
    assert r.status_code == 202, r.text
    assert rec.users == ["ana"]


def test_admin_actor_is_passed_to_the_sync(rec):
    """10.72 (X323) L1: the SPI forwards the Keycloak admin's id (`actor_id`); the sync audits it as actor."""
    for body in (
        {**EVENT, "actor_id": "admin-1"},
        {"type": "group_deleted", "realm": "keyconnect", "time_ms": 1, "group_id": "G1", "actor_id": "admin-1"},
        EVENT,
    ):
        raw = json.dumps(body).encode()
        assert _post(body, signature.sign(SECRET.encode(), raw)).status_code == 202
    assert rec.actors == ["admin-1", "admin-1", "admin-1", None]


def test_unsigned_or_tampered_event_rejected_and_logged(rec, caplog):
    """E320 L1 half (5.35) and the unsigned scenario."""
    raw = json.dumps(EVENT).encode()
    good = signature.sign(SECRET.encode(), raw)
    assert _post(EVENT, None).status_code == 401
    assert _post({**EVENT, "group_id": "admins-group"}, good).status_code == 401
    assert rec.users == []
    assert sum("rejected keycloak event" in m for m in caplog.messages) == 2


def test_group_events_resync_groups(rec):
    for type_ in ("group_changed", "group_deleted"):
        body = {"type": type_, "realm": "keyconnect", "time_ms": 1, "group_id": "G1"}
        raw = json.dumps(body).encode()
        assert _post(body, signature.sign(SECRET.encode(), raw)).status_code == 202
    assert rec.group_syncs == 2
    assert rec.group_users == ["G1"]


def test_secret_unset_rejects_everything(monkeypatch, rec):
    monkeypatch.delenv("KEYCONNECT_EVENTS_HMAC_SECRET")
    raw = json.dumps(EVENT).encode()
    assert _post(EVENT, signature.sign(b"", raw)).status_code == 401
