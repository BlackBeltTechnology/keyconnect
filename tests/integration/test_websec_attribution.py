"""L2 (E3017): LiteLLM-side edits are audited with the best known actor (several admins -> unknown admin).

Reuses WP-sync's `test_sync_admin` helpers: edit a key on the real LiteLLM, add gate log rows around the edit
time, reconcile inside the api container, read the `reconcile.restore` audit actor.
"""

import json
from datetime import datetime, timedelta

from test_sync_admin import AUDIT, GATE_LOG, RECONCILE, kc, rkc  # noqa: F401 (fixtures)
from test_sync_events import full_sync, new_group
from test_sync_keys import _member, _py, route

CLEAR = """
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


def _edit(litellm_admin, secret: str) -> datetime:
    litellm_admin["a"].post("/key/update", json={"key": secret, "rpm_limit": 500}).raise_for_status()
    raw = litellm_admin["a"].get("/key/info", params={"key": secret}).json()["info"]["updated_at"]
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _log(admin: str, at: datetime) -> None:
    assert _py(GATE_LOG, admin, at.isoformat()) == "ok"


def _actors(key_id: str) -> list[str]:
    return json.loads(_py(AUDIT, key_id, "reconcile.restore"))["actors"]


def test_several_admins_in_the_window_audit_unknown_admin(kc, rkc, litellm_admin):  # noqa: F811
    """E3017 (10.50): (a) Ben t-1:00 + Ana t+0:30 -> unknown admin; (b) Ben t-1:59 + Ana t-2:01 -> Ben."""
    gid = new_group(kc, "platform")
    full_sync()
    one = route("create", _member(kc, rkc, "ben", gid), "e3017-b")["body"]
    two = route("create", _member(kc, rkc, "ana", gid), "e3017-a")["body"]
    assert _py(CLEAR) == "ok"  # gateway rows of earlier runs on this slot (e.g. the L3 gate sign-ins) join the windows
    try:
        _cases(litellm_admin, one, two)
    finally:
        _py(CLEAR)  # nor ours (one is 30 s in the future) the windows of later tests


def _cases(litellm_admin, one: dict, two: dict) -> None:
    # (b) first: its rows sit before its edit, so they are in (a)'s window too — (a) stays two admins either way
    t = _edit(litellm_admin, one["secret"])
    _log("adm-ben", t - timedelta(seconds=119))
    _log("adm-ana", t - timedelta(seconds=121))
    _py(RECONCILE)
    t = _edit(litellm_admin, two["secret"])
    _log("adm-ben", t - timedelta(seconds=60))
    _log("adm-ana", t + timedelta(seconds=30))
    _py(RECONCILE)
    for k in (one, two):
        assert litellm_admin["a"].get("/key/info", params={"key": k["secret"]}).json()["info"]["rpm_limit"] == 120
    assert _actors(one["id"]) == ["adm-ben"]
    assert _actors(two["id"]) == ["unknown admin (LiteLLM admin site)"]
