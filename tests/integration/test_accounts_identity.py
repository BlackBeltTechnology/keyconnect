# ruff: noqa: F811  (pytest fixtures imported from test_accounts_logins are parameters here)
"""WP-accounts L2: provider account identity (subscription-accounts "Provider account identity") on the accounts
overlay (`accounts_compose.yaml`; skipped without it): one provider account connects once, answers stay
generic, the 6th duplicate answer in a rolling hour is HTTP 429 (test clock).

Tasks 6.45, 6.54.
"""

import json
import threading
import uuid

import httpx
import pytest
from kcstack import PROXY, wait_until
from test_accounts_logins import APP, _approve, _login, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_sync_events import full_sync
from test_websec_bff import desktop_token, user  # noqa: F401  (fixture)

DUPLICATE = "This account can't be connected here"

AUDITS = """
import asyncio, sys, json
from sqlalchemy import select, func
from keyconnect_api.db.models import Account, AuditEvent
from keyconnect_api.identity import store
async def main():
    uids, pid = sys.argv[1].split(","), sys.argv[2]
    async with store.sessions()() as s:
        dups = await s.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.actor.in_(uids), AuditEvent.action == "account.duplicate"))
        accts = await s.scalar(select(func.count()).select_from(Account).where(
            Account.provider_account_id == pid, Account.status != "disconnected"))
    print(json.dumps({"duplicates": dups, "accounts": accts}))
asyncio.run(main())
"""


def _audits(uids: list[str], pid: str) -> dict:
    return json.loads(_py(AUDITS, ",".join(uids), pid))


@pytest.fixture
def priya(admin, group, fo):
    """A second person in Ben's group (same steps as websec's `user` fixture)."""
    name, password = f"ws-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex
    r = admin.post(
        "/users",
        json={
            "username": name,
            "enabled": True,
            "email": f"{name}@test.invalid",
            "emailVerified": True,
            "firstName": "Priya",
            "lastName": "Accounts",
            "credentials": [{"type": "password", "value": password, "temporary": False}],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    admin.put(f"/users/{uid}/groups/{group[0]}").raise_for_status()
    u = {"id": uid, "username": name, "password": password, "group": group}
    c = httpx.Client(base_url=PROXY, headers={**APP, "Authorization": f"Bearer {desktop_token(u)}"}, timeout=40)
    if not wait_until(lambda: (c.get("/api/app/me").json() or {}).get("group") is not None, timeout=10):
        full_sync()
    c.uid = uid  # type: ignore[attr-defined]
    yield c
    c.close()


def _message(r: httpx.Response) -> str | None:
    b = r.json()
    return b.get("message") or (b.get("error") or {}).get("message")


def test_6_45_same_provider_account_at_the_same_moment(ben, priya, fo):
    pid = f"acct-9-{uuid.uuid4().hex[:6]}"
    pending = []
    for c in (ben, priya):
        st = c.post("/api/app/logins", json={"provider_id": "claude"})
        assert st.status_code == 201, st.text
        pending.append((c, st.json()["login_id"], _approve(fo, st.json()["authorize_url"], pid)))
    out: list = [None, None]

    def finish(i: int) -> None:
        c, login_id, url = pending[i]
        out[i] = c.post(f"/api/app/logins/{login_id}/redirect", json={"redirect_url": url})

    ts = [threading.Thread(target=finish, args=(i,)) for i in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    done = [r for r in out if r.status_code == 200 and r.json().get("status") == "done"]
    assert len(done) == 1, [r.text for r in out]
    other = next(r for r in out if r is not done[0])
    assert _message(other) == DUPLICATE, other.text
    assert _audits([ben.uid, priya.uid], pid) == {"duplicates": 1, "accounts": 1}


def test_6_54_sixth_duplicate_in_the_hour_is_429(ben, priya, fo, clock):
    pid = f"acct-{uuid.uuid4().hex[:6]}"
    assert _login(ben, fo, pid)[1].json()["status"] == "done"
    for _ in range(5):  # t0 .. t0 + a few seconds
        r = _login(priya, fo, pid)[1]
        assert _message(r) == DUPLICATE, r.text
    assert _audits([priya.uid], pid)["duplicates"] == 5
    clock.advance(50 * 60)
    r = _login(priya, fo, pid)[1]
    assert r.status_code == 429, r.text
    assert _audits([priya.uid], pid)["duplicates"] == 6
    clock.advance(11 * 60)  # t0 + 61 min: the first five left the rolling hour
    r = _login(priya, fo, pid)[1]
    assert r.status_code != 429 and _message(r) == DUPLICATE, r.text
