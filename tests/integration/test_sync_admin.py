"""L2: LiteLLM admin seats and reconcile on the real LiteLLM (litellm-admin, identity).

Reconcile and the full sync run once inside the api container (`compose exec`); the 5-minute loop is the
same code. Admin-role state is reset first so the 5-seat cap is not filled by earlier runs on this slot.
"""

import json
import subprocess
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import redis
from kcstack import COMPOSE, REDIS_KC_PORT, ROOT, wait_until
from test_sync_events import admin_client, full_sync, mirror_group, new_group
from test_sync_keys import _member, _py, models_status, route

RECONCILE = """
import asyncio, json
from keyconnect_api.identity import service
r = asyncio.run(service.get().reconcile())
print(json.dumps({"restored": r.restored, "revoked": r.revoked}))
"""

GATE_LOG = """
import asyncio, sys
from datetime import datetime
from keyconnect_api.db.models import GateAccessLog
from keyconnect_api.identity import store
uid, at = sys.argv[1:3]
async def main():
    async with store.sessions()() as s:
        s.add(GateAccessLog(user_id=uid, host="gateway.keyconnect.test", method="POST", path="/key/update",
                            at=datetime.fromisoformat(at)))
        await s.commit()
    print("ok")
asyncio.run(main())
"""

AUDIT = """
import asyncio, json, sys
from sqlalchemy import select, text
from keyconnect_api.db.models import AuditEvent
from keyconnect_api.identity import store
kid, action = sys.argv[1:3]
async def main():
    async with store.sessions()() as s:
        q = select(AuditEvent).where(AuditEvent.object_id == kid, AuditEvent.action == action)
        rows = [a.actor for a in (await s.execute(q)).scalars()]
    refused = []
    for verb in ("update audit_events set actor = 'x'", "delete from audit_events"):
        stmt = verb + " where object_id = :k"
        async with store.sessions()() as s:
            try:
                await s.execute(text(stmt), {"k": kid})
                await s.commit()
            except Exception:
                refused.append(stmt.split()[0])
    print(json.dumps({"actors": rows, "refused": refused}))
asyncio.run(main())
"""


@pytest.fixture(scope="module")
def kc(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def rkc(stack) -> redis.Redis:
    return redis.Redis(port=REDIS_KC_PORT, decode_responses=True)


def _admin_role(kc):
    return kc.get("/roles/keyconnect-admin").json()


def _clear_admins(kc):
    role = _admin_role(kc)
    for u in kc.get("/roles/keyconnect-admin/users", params={"max": 1000}).json():
        kc.request("DELETE", f"/users/{u['id']}/role-mappings/realm", json=[role]).raise_for_status()


def _litellm_user(litellm_admin, uid: str) -> dict | None:
    r = litellm_admin["a"].get("/user/info", params={"user_id": uid})
    if r.status_code != 200:
        return None
    return r.json().get("user_info")


def test_admin_grant_and_removal_create_and_delete_the_litellm_user(kc, rkc, litellm_admin):
    """X132 (5.74): grant -> LiteLLM user `proxy_admin`; removal -> none; keys stay team keys with kc_user."""
    _clear_admins(kc)
    full_sync()
    gid = new_group(kc, "platform")
    full_sync()
    uid = _member(kc, rkc, "ben", gid)
    secret = route("create", uid, "laptop")["body"]["secret"]
    kc.post(f"/users/{uid}/role-mappings/realm", json=[_admin_role(kc)]).raise_for_status()
    assert wait_until(lambda: rkc.hget(f"kc:user:{uid}", "is_admin") == "1", timeout=10)
    full_sync()
    u = _litellm_user(litellm_admin, uid)
    assert u is not None and u["user_role"] == "proxy_admin"
    kc.request("DELETE", f"/users/{uid}/role-mappings/realm", json=[_admin_role(kc)]).raise_for_status()
    assert wait_until(lambda: rkc.hget(f"kc:user:{uid}", "is_admin") == "0", timeout=10)
    full_sync()
    assert _litellm_user(litellm_admin, uid) is None
    info = litellm_admin["a"].get("/key/info", params={"key": secret}).json()["info"]
    assert info["metadata"]["kc_user"] == uid and info["team_id"] and not info.get("user_id")


def test_admin_unblock_of_suspended_key_is_reverted(kc, rkc, litellm_admin):
    """X150 (5.92): owner in 0 groups -> key blocked; admin unblocks in LiteLLM; reconcile blocks it again."""
    gid = new_group(kc, "platform")
    full_sync()
    uid = _member(kc, rkc, "ana", gid)
    created = route("create", uid, "laptop")["body"]
    kc.delete(f"/users/{uid}/groups/{gid}").raise_for_status()
    assert wait_until(lambda: mirror_group(rkc, uid)[0] == "none", timeout=10)
    assert wait_until(lambda: models_status(created["secret"], "a") == 401, timeout=70)
    litellm_admin["a"].post("/key/unblock", json={"key": created["secret"]}).raise_for_status()
    _py(RECONCILE)  # (the api's own 5-minute pass may get there first; the outcome is the same)
    assert litellm_admin["a"].get("/key/info", params={"key": created["secret"]}).json()["info"]["blocked"]
    assert wait_until(lambda: models_status(created["secret"], "a") == 401, timeout=70)
    assert len(json.loads(_py(AUDIT, created["id"], "reconcile.restore"))["actors"]) == 1


# Gateway visits of earlier tests (e.g. test_release_gate.py's admin) fall inside the 2-minute window when they ran
# shortly before: clear them so the window holds only this test's rows.
MOVE_GATE_LOG = """
import asyncio, sys
from datetime import datetime
from sqlalchemy import update
from keyconnect_api.db.models import GateAccessLog
from keyconnect_api.identity import store
uid, at = sys.argv[1:3]
async def main():
    async with store.sessions()() as s:
        q = update(GateAccessLog).where(GateAccessLog.user_id == uid, GateAccessLog.host.like("gateway.%"))
        n = (await s.execute(q.values(at=datetime.fromisoformat(at)))).rowcount
        await s.commit()
    print("ok" if n == 1 else f"moved {n}")
asyncio.run(main())
"""

CLEAR_GATE_LOG = """
import asyncio
from sqlalchemy import delete
from keyconnect_api.db.models import GateAccessLog
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s:
        await s.execute(delete(GateAccessLog).where(GateAccessLog.host.like("gateway.%")))
        await s.commit()
    print("ok")
asyncio.run(main())
"""


def _edit_then_log(litellm_admin, secret: str, admin: str, before_s: int) -> None:
    if before_s < 120:
        # the api's own 5-minute pass may restore the edit before the exact row below exists (CI run
        # 45355273255): a row written first, well inside the window, attributes that pass to the same admin
        assert _py(GATE_LOG, admin, (datetime.now(UTC) - timedelta(seconds=60)).isoformat()) == "ok"
    litellm_admin["a"].post("/key/update", json={"key": secret, "rpm_limit": 500}).raise_for_status()
    raw = litellm_admin["a"].get("/key/info", params={"key": secret}).json()["info"]["updated_at"]
    edit = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    exact = (edit - timedelta(seconds=before_s)).isoformat()
    assert _py(MOVE_GATE_LOG if before_s < 120 else GATE_LOG, admin, exact) == "ok"


def test_restore_attributes_the_admin_within_two_minutes(kc, rkc, litellm_admin):
    """X151 (5.93): gate log 1:59 before the edit -> that admin; 2:01 -> unknown admin; audit append-only."""
    assert _py(CLEAR_GATE_LOG) == "ok"
    gid = new_group(kc, "platform")
    full_sync()
    near = route("create", _member(kc, rkc, "ben", gid), "near")["body"]
    far = route("create", _member(kc, rkc, "cid", gid), "far")["body"]
    # far first: its log row must not fall inside the near edit's window (and vice versa)
    _edit_then_log(litellm_admin, far["secret"], "adm-far", 121)
    _py(RECONCILE)
    _edit_then_log(litellm_admin, near["secret"], "adm-near", 119)
    _py(RECONCILE)
    for k in (near, far):
        assert litellm_admin["a"].get("/key/info", params={"key": k["secret"]}).json()["info"]["rpm_limit"] == 120
    near_audit = json.loads(_py(AUDIT, near["id"], "reconcile.restore"))
    assert near_audit["actors"] == ["adm-near"] and near_audit["refused"] == ["update", "delete"]
    assert json.loads(_py(AUDIT, far["id"], "reconcile.restore"))["actors"] == ["unknown admin (LiteLLM admin site)"]


RULES = """
import asyncio, json, sys
from sqlalchemy import select
from keyconnect_api.db.models import GroupSharingRules, OperatorAlert
from keyconnect_api.identity import service, store
gid, tick = sys.argv[1:3]
async def main():
    if tick == "1":
        await service.get().tick()
    async with store.sessions()() as s:
        row = await s.get(GroupSharingRules, gid)
        q = select(OperatorAlert.incident).where(OperatorAlert.resolved_at.is_(None))
        alerts = list((await s.execute(q)).scalars())
    print(json.dumps({"rules": row.rules if row else None, "alerts": alerts}))
asyncio.run(main())
"""


def _sharing(kc, gid: str, name: str, raw: str) -> None:
    kc.put(f"/groups/{gid}", json={"name": name, "attributes": {"keyconnect.sharing": [raw]}}).raise_for_status()


def test_unparseable_rules_and_keycloak_down_keep_last_valid_rules(kc):
    """X143 (5.85): unparseable `keyconnect.sharing` -> last valid rules stay + alert; Keycloak down -> same."""
    gid = new_group(kc, "platform")
    name = kc.get(f"/groups/{gid}").json()["name"]
    _sharing(kc, gid, name, json.dumps({"highestLimit": 70}))
    full_sync()
    assert json.loads(_py(RULES, gid, "0"))["rules"]["highestLimit"] == 70
    _sharing(kc, gid, name, "{not json")
    full_sync()
    state = json.loads(_py(RULES, gid, "0"))
    assert state["rules"]["highestLimit"] == 70 and f"sharing_rules_invalid:{gid}" in state["alerts"]
    subprocess.run([*COMPOSE, "stop", "keycloak"], cwd=ROOT, check=True, capture_output=True)
    try:
        state = json.loads(_py(RULES, gid, "1"))
        assert state["rules"]["highestLimit"] == 70 and "keycloak_unreachable" in state["alerts"]
    finally:
        subprocess.run([*COMPOSE, "up", "-d", "--wait", "keycloak"], cwd=ROOT, check=True, capture_output=True)
    assert "keycloak_unreachable" not in json.loads(_py(RULES, gid, "1"))["alerts"]
