"""L1: `/api/web/access` and `/api/web/keys` (identity) on the fake LiteLLM; the principal is overridden
(web sessions and CSRF are WP-websec's)."""

import hashlib
import uuid

import httpx
import pytest
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, web_csrf, web_principal
from keyconnect_api.db.models import ApiKey, AuditEvent
from keyconnect_api.identity import service
from sqlalchemy import select


@pytest.fixture
async def web(sync, keycloak):
    keycloak.group("G1", "platform")
    keycloak.user("ben", "G1")
    keycloak.user("ana", "G1")
    keycloak.user("adm", admin=True)
    await sync.full()
    service.set_sync(sync)
    app = create_app()
    who = {"p": Principal("ben", "G1", "one", False, "web")}
    app.dependency_overrides[web_principal] = lambda: who["p"]
    app.dependency_overrides[web_csrf] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
        c.who = who  # type: ignore[attr-defined]
        yield c
    service.set_sync(None)


async def _audit(sessions, action):
    async with sessions() as s:
        return list((await s.execute(select(AuditEvent).where(AuditEvent.action == action))).scalars())


async def test_access_page_data(web):
    r = await web.get("/api/web/access")
    assert r.status_code == 200
    body = r.json()
    assert body["base_url"].endswith("/v1") and body["key_prefix"] == "sk-kc-"
    assert body["chat_completions_families"] == []


async def test_create_lists_prefix_only_and_binds_team(web, fake_litellm, sessions):
    """E327 L1 half (5.42) + "Key created in the web client": sk-kc- secret once, team key with kc_user."""
    r = await web.post("/api/web/keys", json={"name": "laptop"})
    assert r.status_code == 201
    created = r.json()
    secret = created["secret"]
    assert secret.startswith("sk-kc-") and created["status"] == "active"
    info = fake_litellm.keys[hashlib.sha256(secret.encode()).hexdigest()]
    assert info["metadata"]["kc_user"] == "ben" and info["team_id"]
    listed = (await web.get("/api/web/keys")).json()
    assert [k["name"] for k in listed] == ["laptop"]
    assert secret.startswith(listed[0]["prefix"]) and listed[0]["prefix"] != secret
    assert "secret" not in listed[0]
    assert listed[0]["models"] == "All models of your group"
    assert len(await _audit(sessions, "key.create")) == 1


async def test_create_without_one_group_is_403(web, fake_litellm):
    """E314 L1 half (5.29): an admin in no group cannot create a key."""
    web.who["p"] = Principal("adm", None, "none", True, "web")
    r = await web.post("/api/web/keys", json={"name": "ops"})
    assert r.status_code == 403 and r.json()["error"]["type"] == "keyconnect_group_required"
    assert fake_litellm.writes("/key/generate") == []


async def test_revoke_marks_revoked_and_is_idempotent(web, fake_litellm, sessions, sync):
    """E332 L1 half (5.47): a second revoke makes no LiteLLM call and no second audit row."""
    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 204
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 204
    await sync.drain()
    assert len(fake_litellm.writes("/key/block")) == 1
    assert len(fake_litellm.writes("/key/delete")) == 1
    listed = (await web.get("/api/web/keys")).json()
    assert listed[0]["status"] == "revoked"
    assert len(await _audit(sessions, "key.revoke")) == 1


async def test_revoke_foreign_key_is_404(web, fake_litellm, sessions):
    """E331 L1 half (5.46): Ana cannot revoke Ben's key; it stays active, no audit row."""
    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    web.who["p"] = Principal("ana", "G1", "one", False, "web")
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 404
    assert (await web.delete(f"/api/web/keys/{uuid.uuid4()}")).status_code == 404
    assert fake_litellm.writes("/key/delete") == []
    async with sessions() as s:
        assert (await s.get(ApiKey, uuid.UUID(kid))).status == "active"
    assert await _audit(sessions, "key.revoke") == []


async def test_revoke_with_litellm_down_is_5xx_and_stays_active(web, fake_litellm, sessions):
    """X307 L1 half (5.100): LiteLLM failing -> 5xx, key still Active (never shown Revoked while it works)."""
    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    fake_litellm.fail["/key/block"] = 503
    fake_litellm.fail["/key/info"] = 503
    r = await web.delete(f"/api/web/keys/{kid}")
    assert r.status_code == 503 and r.json()["error"]["type"] == "keyconnect_unavailable"
    fake_litellm.fail.clear()
    listed = (await web.get("/api/web/keys")).json()
    assert listed[0]["status"] == "active"
    assert fake_litellm.writes("/key/delete") == []


async def test_revoke_blocks_first_and_answers_before_a_slow_delete(web, fake_litellm, sync, monkeypatch):
    """Production fix (P101 at ~300k spend rows): `/key/delete` can take > 60 s. Revoking answers once
    `/key/block` succeeded (the key is refused everywhere), shows Revoked, and deletes in the background."""
    import asyncio

    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    secret_hash = next(iter(fake_litellm.keys))
    release = asyncio.Event()
    real_delete = sync.ll.delete_key

    async def slow_delete(session, khash):
        await release.wait()
        return await real_delete(session, khash)

    monkeypatch.setattr(sync.ll, "delete_key", slow_delete)
    r = await asyncio.wait_for(web.delete(f"/api/web/keys/{kid}"), 5)
    assert r.status_code == 204
    assert fake_litellm.keys[secret_hash]["blocked"] is True  # refused before the answer
    assert (await web.get("/api/web/keys")).json()[0]["status"] == "revoked"
    release.set()
    await sync.drain()
    assert secret_hash not in fake_litellm.keys


async def test_background_delete_of_an_already_deleted_key_is_done_at_once(web, fake_litellm, sync, sessions):
    """A second delete (reconcile racing the route's task) gets 404 and LiteLLM's deleted-key record from
    `/key/info`: done, no retries."""
    from keyconnect_api.litellm_admin import keys as api_keys

    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 204
    await sync.drain()
    async with sessions() as s:
        key = await s.get(ApiKey, uuid.UUID(kid))
        deletes = len(fake_litellm.writes("/key/delete"))
        await api_keys.delete_revoked(s, sync.ll, key.token_hash)  # no raise
    assert len(fake_litellm.writes("/key/delete")) == deletes + 1


async def test_failed_background_delete_is_retried(web, fake_litellm, sync, sessions):
    """The delete after the block is retried with backoff; each attempt leaves a write-log row."""
    from keyconnect_api.db.models import LitellmWriteLog

    sync.purge_backoff_s = 0
    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    fake_litellm.fail_n["/key/delete"] = 2
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 204
    await sync.drain()
    assert fake_litellm.keys == {}
    async with sessions() as s:
        rows = (await s.execute(select(LitellmWriteLog).where(LitellmWriteLog.op == "delete"))).scalars().all()
    assert sum("503" in (r.error or "") for r in rows) == 2  # a racing reconcile may add one 404 (already gone)
    assert [r.ok for r in rows].count(True) == 1


async def test_access_lists_families_from_the_release_file(web, tmp_path, monkeypatch):
    """F110 L1 half (4.29): the release bakes the families failing their `openai-responses` conformance run into the
    image; the access route lists them, read on every call; a missing or malformed file lists none."""
    from keyconnect_api.routes.web import keys as keys_route

    f = tmp_path / "chat-completions-families.json"
    monkeypatch.setattr(keys_route, "CHAT_FAMILIES_FILE", f)
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == []  # missing
    f.write_text('["Kimi"]')
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == ["Kimi"]
    f.write_text("[]")
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == []
    f.write_text('{"Kimi": 1}')
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == []
