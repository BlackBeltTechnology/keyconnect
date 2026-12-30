"""L1: `/api/web/access` and `/api/web/keys` (identity) on the fake LiteLLM; the principal is overridden
(web sessions and CSRF are WP-websec's)."""

import hashlib
import uuid

import httpx
import pytest
from keyconnect_api import keyauth
from keyconnect_api.app import create_app
from keyconnect_api.auth import Principal, web_csrf, web_principal
from keyconnect_api.db.models import ApiKey, AuditEvent
from keyconnect_api.identity import service
from sqlalchemy import select


@pytest.fixture
async def web(sync, people, redis):
    await people.group("G1", "platform")
    await people.user("ben", "G1")
    await people.user("ana", "G1")
    await people.user("adm", admin=True)
    service.set_sync(sync)
    keyauth.configure(None, redis)
    app = create_app()
    who = {"p": Principal("ben", "G1", "one", False, "web")}
    app.dependency_overrides[web_principal] = lambda: who["p"]
    app.dependency_overrides[web_csrf] = lambda: None
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://kc") as c:
        c.who = who  # type: ignore[attr-defined]
        yield c
    service.set_sync(None)
    keyauth.configure(None, None)


async def _audit(sessions, action):
    async with sessions() as s:
        return list((await s.execute(select(AuditEvent).where(AuditEvent.action == action))).scalars())


async def test_access_page_data(web):
    r = await web.get("/api/web/access")
    assert r.status_code == 200
    body = r.json()
    assert body["base_url"].endswith("/v1") and body["key_prefix"] == "sk-kc-"
    assert body["chat_completions_families"] == []


async def test_access_says_whether_the_group_has_a_model_for_the_caller(web, redis):
    """The API access page's "No models yet": the same answer as the caller's own /v1/models."""
    assert (await web.get("/api/web/access")).json()["has_models"] is False
    await redis.sadd("kc:group:G1:accounts", "a1")
    await redis.sadd("kc:acct:a1:models", "deepseek/deepseek-chat")
    await redis.hset("kc:acct:a1", mapping={"owner": "ana", "group": "G1", "status": "active", "sharing": "0"})
    assert (await web.get("/api/web/access")).json()["has_models"] is False  # Ana's own, not shared
    await redis.hset("kc:acct:a1", "sharing", "1")
    assert (await web.get("/api/web/access")).json()["has_models"] is True
    web.who["p"] = Principal("adm", None, "none", True, "web")
    assert (await web.get("/api/web/access")).json()["has_models"] is False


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


async def test_revoke_deletes_and_is_idempotent(web, fake_litellm, sessions, sync):
    """E332 L1 half (5.47): revoke = delete: blocked at once, `/key/delete` in LiteLLM, gone from the list; the row
    stays Revoked (audit trail, reconcile knows the hash, KPI history). A second revoke makes no LiteLLM call and no
    second audit row."""
    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 204
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 204
    await sync.drain()
    assert len(fake_litellm.writes("/key/block")) == 1
    assert len(fake_litellm.writes("/key/delete")) == 1
    assert (await web.get("/api/web/keys")).json() == []
    async with sessions() as s:
        row = await s.get(ApiKey, uuid.UUID(kid))
        assert row.status == "revoked" and row.revoked_at is not None
        assert row.token_hash not in fake_litellm.keys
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
    assert (await web.get("/api/web/keys")).json() == []  # gone from the list before the slow delete ends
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
    f = tmp_path / "chat-completions-families.json"
    monkeypatch.setenv("KEYCONNECT_CHAT_FAMILIES_FILE", str(f))
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == []  # missing
    f.write_text('["Kimi"]')
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == ["Kimi"]
    f.write_text("[]")
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == []
    f.write_text('{"Kimi": 1}')
    assert (await web.get("/api/web/access")).json()["chat_completions_families"] == []


async def test_duplicate_name_is_409_without_a_litellm_write(web, fake_litellm):
    """Names are unique per user among listed keys, case-insensitive: 409 `keyconnect_conflict`, nothing issued."""
    assert (await web.post("/api/web/keys", json={"name": "Boti2"})).status_code == 201
    r = await web.post("/api/web/keys", json={"name": "boti2"})
    assert r.status_code == 409 and r.json()["error"]["type"] == "keyconnect_conflict"
    assert len(fake_litellm.writes("/key/generate")) == 1
    assert [k["name"] for k in (await web.get("/api/web/keys")).json()] == ["Boti2"]
    web.who["p"] = Principal("ana", "G1", "one", False, "web")  # another user may use the same name
    assert (await web.post("/api/web/keys", json={"name": "Boti2"})).status_code == 201


async def test_double_submit_creates_one_key(web, fake_litellm):
    """The staging bug: two POSTs of one form 35 ms apart. Exactly one key; the other answers 409."""
    import asyncio

    a, b = await asyncio.gather(
        web.post("/api/web/keys", json={"name": "Boti2"}), web.post("/api/web/keys", json={"name": "Boti2"})
    )
    assert sorted([a.status_code, b.status_code]) == [201, 409]
    assert len(fake_litellm.writes("/key/generate")) == 1
    assert len((await web.get("/api/web/keys")).json()) == 1


async def test_name_of_a_revoked_key_can_be_reused(web, sync):
    kid = (await web.post("/api/web/keys", json={"name": "laptop"})).json()["id"]
    assert (await web.delete(f"/api/web/keys/{kid}")).status_code == 204
    await sync.drain()
    assert (await web.post("/api/web/keys", json={"name": "laptop"})).status_code == 201


async def test_db_refuses_two_listed_keys_with_one_name(web, sessions):
    """Backstop for replicas (the sync lock is per process): partial unique index on (user_id, name) of non-revoked
    keys; a create losing that race answers 409 and its LiteLLM key is deleted."""
    import sqlalchemy as sa

    assert (await web.post("/api/web/keys", json={"name": "ci"})).status_code == 201
    async with sessions() as s:
        s.add(ApiKey(user_id="ben", group_id="G1", name="ci", prefix="sk-kc-x", token_hash="h-dup", status="active"))
        with pytest.raises(sa.exc.IntegrityError):
            await s.commit()


async def test_lost_race_at_the_db_answers_409_and_deletes_the_litellm_key(web, fake_litellm, sync, monkeypatch):
    from keyconnect_api.routes.web import keys as route

    monkeypatch.setattr(route, "_name_taken", _never_taken)
    assert (await web.post("/api/web/keys", json={"name": "ci"})).status_code == 201
    r = await web.post("/api/web/keys", json={"name": "ci"})
    assert r.status_code == 409 and r.json()["error"]["type"] == "keyconnect_conflict"
    await sync.drain()
    assert len(fake_litellm.writes("/key/generate")) == 2
    assert len(fake_litellm.keys) == 1  # the loser's key is deleted again
    assert len((await web.get("/api/web/keys")).json()) == 1


async def _never_taken(*_a, **_k) -> bool:
    return False
