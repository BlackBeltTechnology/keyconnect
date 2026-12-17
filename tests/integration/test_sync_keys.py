"""L2: personal API keys on the real LiteLLM replicas (identity).

Web sessions are WP-websec's, so the key routes are called in the keyconnect-api container with a
`Principal` built from the synced membership (the same handler code the browser route runs). The issued
secret is then used against both LiteLLM replicas directly.
"""

import hashlib
import json
import subprocess
import time

import httpx
import kcmembership as members
import pytest
import redis
from kcstack import COMPOSE, LITELLM, REDIS_KC_PORT, ROOT, wait_until
from test_gateway_models import API_B
from test_sync_events import API, admin_client, full_sync, mirror_group, new_group, new_user


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


ROUTE = """
import asyncio, json, sys, uuid
from keyconnect_api.auth import Principal
from keyconnect_api.errors import KeyConnectError
from keyconnect_api.identity import service, store
from keyconnect_api.routes.web import keys as r
op, uid, arg = sys.argv[1:4]
async def main():
    res = await store.resolve(uid)
    p = Principal(uid, res.group_id if res else None, res.group_state if res else "none", False, "web")
    try:
        if op == "create":
            out = (await r.create_key(r.KeyCreate(name=arg), p)).model_dump(mode="json")
        elif op == "revoke":
            out = await r.revoke_key(uuid.UUID(arg), p)
            print(json.dumps({"status": 200, "body": out}), flush=True)  # answered: the key is blocked
            await service.get().drain()  # this one-shot process keeps the background delete alive
        else:
            out = [k.model_dump(mode="json") for k in await r.list_keys(p)]
        print(json.dumps({"status": 200, "body": out}))
    except KeyConnectError as e:
        print(json.dumps({"status": e.status, "code": e.code.value}))
asyncio.run(main())
"""

COUNT = """
import asyncio, sys
from sqlalchemy import func, select
from keyconnect_api.db.models import AuditEvent, LitellmWriteLog
from keyconnect_api.identity import store
kid, h = sys.argv[1:3]
async def main():
    async with store.sessions()() as s:
        a = await s.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.action == "key.revoke", AuditEvent.object_id == kid))
        d = await s.scalar(select(func.count()).select_from(LitellmWriteLog).where(
            LitellmWriteLog.object_type == "key", LitellmWriteLog.op == "delete", LitellmWriteLog.object_id == h,
            LitellmWriteLog.ok.is_(True)))  # a reconcile racing the background delete may log one 404
        print(a, d)
asyncio.run(main())
"""


def _py(code: str, *args: str) -> str:
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", code, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert p.returncode == 0, p.stderr[-2000:]
    return p.stdout.strip().splitlines()[-1]


def route(op: str, uid: str, arg: str = "") -> dict:
    return json.loads(_py(ROUTE, op, uid, arg))


def models_status(secret: str, replica: str) -> int:
    return httpx.get(f"{LITELLM[replica]}/v1/models", headers={"Authorization": f"Bearer {secret}"}).status_code


def _member(kc, rkc, prefix: str, gid: str) -> str:
    uid = new_user(kc, prefix)
    members.join(uid, gid)
    assert wait_until(lambda: mirror_group(rkc, uid) == ("one", gid), timeout=10)
    return uid


@pytest.fixture(scope="module")
def platform(kc):
    gid = new_group(kc, "platform")
    full_sync()  # team exists before the first key
    return gid


def test_created_key_uses_sk_kc_and_lists_prefix_only(kc, rkc, platform, litellm_admin):
    """E327 (5.42) + "Key created in the web client": sk-kc- secret, listed prefix, team key with kc_user."""
    uid = _member(kc, rkc, "ben", platform)
    created = route("create", uid, "laptop")
    assert created["status"] == 200, created
    secret = created["body"]["secret"]
    assert secret.startswith("sk-kc-")
    listed = route("list", uid)["body"]
    assert [k["name"] for k in listed] == ["laptop"] and "secret" not in listed[0]
    assert secret.startswith(listed[0]["prefix"]) and len(listed[0]["prefix"]) < len(secret)
    info = litellm_admin["a"].get("/key/info", params={"key": secret}).json()["info"]
    assert info["metadata"]["kc_user"] == uid and info["team_id"]
    assert info["rpm_limit"] == 120 and info["max_parallel_requests"] == 8
    assert models_status(secret, "a") == 200 and models_status(secret, "b") == 200


def test_revoke_twice_one_delete_one_audit_row_401_on_both_replicas(kc, rkc, platform):
    """E332 (5.47) + "Revoked key stops working on every replica" (within 60 s)."""
    uid = _member(kc, rkc, "ben", platform)
    created = route("create", uid, "laptop")["body"]
    assert route("revoke", uid, created["id"])["status"] == 200
    assert route("revoke", uid, created["id"])["status"] == 200
    assert route("list", uid)["body"] == []  # revoke = delete: the key leaves the list (record kept, 11.K2)
    assert wait_until(lambda: models_status(created["secret"], "a") == 401, timeout=60)
    assert wait_until(lambda: models_status(created["secret"], "b") == 401, timeout=60)
    h = hashlib.sha256(created["secret"].encode()).hexdigest()
    assert _py(COUNT, created["id"], h) == "1 1"


def test_member_cannot_revoke_another_members_key(kc, rkc, platform):
    """E331 (5.46): Ana's revoke of Ben's key is refused; it keeps working; 0 audit rows."""
    ben, ana = _member(kc, rkc, "ben", platform), _member(kc, rkc, "ana", platform)
    created = route("create", ben, "laptop")["body"]
    assert route("revoke", ana, created["id"]) == {"status": 404, "code": "keyconnect_not_found"}
    assert models_status(created["secret"], "a") == 200
    h = hashlib.sha256(created["secret"].encode()).hexdigest()
    assert _py(COUNT, created["id"], h) == "0 0"


def test_member_without_group_cannot_create_and_old_key_stops(kc, rkc, platform):
    """E314 (5.29) key half: removed from the group -> key rejected within 60 s, create 403."""
    uid = _member(kc, rkc, "adm", platform)
    created = route("create", uid, "ops")["body"]
    members.leave(uid, platform)
    assert wait_until(lambda: mirror_group(rkc, uid)[0] == "none", timeout=10)
    assert wait_until(lambda: models_status(created["secret"], "a") == 401, timeout=70)
    assert route("create", uid, "ops2") == {"status": 403, "code": "keyconnect_group_required"}


def test_revoke_with_litellm_stopped_is_5xx_and_never_mixed(kc, rkc, platform):
    """X307 (5.100): LiteLLM down -> 503 and the key stays Active; after restart it still works and is Active."""
    uid = _member(kc, rkc, "ben", platform)
    created = route("create", uid, "laptop")["body"]
    # both replicas: compose DNS "litellm" also names litellm-b (alias in the test example's litellm-b)
    subprocess.run([*COMPOSE, "stop", "litellm", "litellm-b"], cwd=ROOT, check=True, capture_output=True, timeout=300)
    try:
        assert route("revoke", uid, created["id"]) == {"status": 503, "code": "keyconnect_unavailable"}
        assert route("list", uid)["body"][0]["status"] == "active"
    finally:
        subprocess.run(
            [*COMPOSE, "up", "-d", "--wait", "litellm", "litellm-b"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            timeout=600,
        )
    # healthy (plugin readiness on :4001) can come before the proxy port answers: reset connections until then
    assert wait_until(lambda: _models_ok(created["secret"]), timeout=60, interval=1)
    assert route("list", uid)["body"][0]["status"] == "active"


def _models_ok(secret: str) -> bool:
    try:
        return models_status(secret, "a") == 200
    except httpx.TransportError:
        return False


def test_key_is_one_team_key_without_litellm_user(kc, rkc, platform, litellm_admin):
    """E326 (5.41): exactly 1 key, team = the group's team, kc_user = member, no LiteLLM user."""
    uid = _member(kc, rkc, "ana", platform)
    secret = route("create", uid, "laptop")["body"]["secret"]
    team_id = litellm_admin["a"].get("/key/info", params={"key": secret}).json()["info"]["team_id"]
    team = [t for t in litellm_admin["a"].get("/team/list").json() if t["team_id"] == team_id]
    assert team and team[0]["metadata"]["kc_group_id"] == platform
    params = {"team_id": team_id, "return_full_object": "true", "size": 100}
    keys = litellm_admin["a"].get("/key/list", params=params).json()["keys"]
    mine = [k for k in keys if (k.get("metadata") or {}).get("kc_user") == uid]
    assert len(mine) == 1 and not mine[0].get("user_id")


def test_group_rename_keeps_one_team(kc, litellm_admin):
    """E304 (5.19): rename in KeyConnect + two reconciles -> still exactly 1 team for the group id, same team, new
    alias."""
    gid = new_group(kc, "platform")
    full_sync()

    def teams():
        return [
            t
            for t in litellm_admin["a"].get("/team/list").json()
            if (t.get("metadata") or {}).get("kc_group_id") == gid
        ]

    before = teams()
    assert len(before) == 1
    new_name = f"core-{gid[:6]}"
    members.rename(gid, new_name)
    full_sync()
    full_sync()
    after = teams()
    assert [t["team_id"] for t in after] == [before[0]["team_id"]] and after[0]["team_alias"] == new_name


RESOLVE = """
import asyncio, sys
from keyconnect_api.identity import store
r = asyncio.run(store.resolve(sys.argv[1]))
print(r.group_id if r else None)
"""


def _team_of(litellm_admin, gid: str) -> str:
    teams = litellm_admin["a"].get("/team/list").json()
    return next(t["team_id"] for t in teams if (t.get("metadata") or {}).get("kc_group_id") == gid)


def test_moves_end_in_the_last_group(stack, kc, rkc, litellm_admin):
    """A->B->C in quick succession -> Ana in C (Postgres, redis-kc), key in team C (each move applies in its own
    request; there are no Keycloak events to arrive out of order any more)."""
    a, b, c = new_group(kc, "a"), new_group(kc, "b"), new_group(kc, "c")
    full_sync()
    uid = _member(kc, rkc, "ana", a)
    secret = route("create", uid, "laptop")["body"]["secret"]
    members.home(uid, b)
    members.home(uid, c)
    assert mirror_group(rkc, uid) == ("one", c)
    assert _py(RESOLVE, uid) == c and mirror_group(rkc, uid) == ("one", c)
    info = litellm_admin["a"].get("/key/info", params={"key": secret}).json()["info"]
    assert info["team_id"] == _team_of(litellm_admin, c) and not info.get("blocked")


def test_litellm_down_during_a_suspension_reconcile_blocks_the_key(kc, rkc, platform):
    """membership "LiteLLM down during a suspension": the change stands and is refused at once from the records
    (redis-kc says suspended), the key block is pending; the next reconcile blocks it on both replicas."""
    boss = new_user(kc, "boss")
    members.grant(boss)
    uid = _member(kc, rkc, "bob", platform)
    secret = route("create", uid, "laptop")["body"]["secret"]
    subprocess.run([*COMPOSE, "stop", "litellm", "litellm-b"], cwd=ROOT, check=True, capture_output=True, timeout=300)
    try:
        assert members.suspend(uid)["status"] == "suspended"
        assert rkc.hget(f"kc:user:{uid}", "enabled") == "0"
    finally:
        subprocess.run(
            [*COMPOSE, "up", "-d", "--wait", "litellm", "litellm-b"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            timeout=600,
        )
    assert wait_until(lambda: _models_status_or_none(secret, "a") is not None, timeout=60, interval=1)
    full_sync()  # the 5-minute reconcile, once
    assert wait_until(lambda: models_status(secret, "a") == 401 and models_status(secret, "b") == 401, timeout=70)


def _models_status_or_none(secret: str, replica: str) -> int | None:
    try:
        return models_status(secret, replica)
    except httpx.TransportError:
        return None


NO_BUST = "from keyconnect_api.litellm_admin import keys as _k\nasync def _nobust(*a, **kw): pass\n_k.bust = _nobust\n"


def test_revoke_without_pubsub_is_401_on_every_replica_within_the_cache_ttl(kc, rkc, platform):
    """X306 (5.99): the `kc:chan:keycache` bust is lost (publish dropped) -> `GET /v1/models` with the revoked key
    is 401 on both keyconnect-api replicas within 15 s (cache TTL) and on both LiteLLM replicas within 60 s."""
    uid = _member(kc, rkc, "ben", platform)
    created = route("create", uid, "laptop")["body"]
    secret = created["secret"]
    apis = (API, API_B)

    def api_models(base: str) -> int:
        return httpx.get(f"{base}/v1/models", headers={"Authorization": f"Bearer {secret}"}, timeout=10).status_code

    assert [api_models(b) for b in apis] == [200, 200]  # cached on both replicas
    assert json.loads(_py(NO_BUST + ROUTE, "revoke", uid, created["id"]))["status"] == 200
    start = time.monotonic()  # the route returns right after the LiteLLM delete
    assert wait_until(lambda: all(api_models(b) == 401 for b in apis), timeout=15, interval=0.2)
    assert wait_until(lambda: models_status(secret, "a") == 401 and models_status(secret, "b") == 401, timeout=60)
    assert time.monotonic() - start <= 60
