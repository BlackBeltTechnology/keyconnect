# ruff: noqa: F811  (pytest fixtures imported from test_accounts_logins are parameters here)
"""WP-accounts L2: token refresh against the fake OAuth server and the real LiteLLM (through the
`litellm-fault` proxy of `accounts_compose.yaml`; skipped without it). A refresh is run the way a worker
runs it: `refresh_account` in a separate python process inside the keyconnect-api container.

Tasks 6.19, 6.20, 6.31, 6.32, 6.33, 6.39, 6.47, 6.48, 6.56, 6.57.
"""

import json
import subprocess
import time
import uuid

import httpx
import pytest
from kcstack import COMPOSE, ROOT, wait_until
from test_accounts_logins import COMPOSE_A, _login, _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_websec_bff import user  # noqa: F401  (fixture)

REFRESH = """
import asyncio, sys, uuid
from keyconnect_api.accounts import refresh, service
async def main():
    deps = service.get()
    out = await refresh.refresh_account(deps, uuid.UUID(sys.argv[1]))
    print(out, ",".join(deps.alerts) or "-", deps.now())
asyncio.run(main())
"""

STATE = """
import asyncio, sys, uuid, json
from keyconnect_api.accounts import service
from keyconnect_api.db.models import Account, AccountCredential, PendingRefresh
async def main():
    deps = service.get()
    aid = uuid.UUID(sys.argv[1])
    async with deps.sessions() as s:
        a = await s.get(Account, aid)
        c = await s.get(AccountCredential, aid)
        p = await s.get(PendingRefresh, aid)
        ts = lambda v: v.timestamp() if v else None
        print(json.dumps({
            "status": a.status, "deployment_id": a.deployment_id, "pending": p is not None,
            "ciphertext": c.ciphertext.hex() if c else None,
            "secret": deps.ring.open_json(c.ciphertext, c.key_id) if c else None,
            "failures": c.refresh_failures if c else None, "last_error": c.last_error if c else None,
            "next_refresh_at": ts(c.next_refresh_at) if c else None, "now": deps.now(),
            "synced": c.deployment_synced if c else None}))
asyncio.run(main())
"""

# A higher definition version whose token URL moved to /v2/token (definitions are data, 6.33)
MOVE_TOKEN_URL = """
import asyncio, sys
from sqlalchemy import select, func
from keyconnect_api.accounts import definitions
from keyconnect_api.db.models import ProviderDefinition
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s, s.begin():
        d = await definitions.active(s, "claude")
        body = d.model_dump(by_alias=True, mode="json")
        body["oauth"]["tokenUrl"] = sys.argv[1]
        top = await s.scalar(select(func.max(ProviderDefinition.version)).where(ProviderDefinition.id == "claude"))
        body["version"] = top + 1
        definitions.parse(body)
        s.add(ProviderDefinition(id="claude", version=body["version"], family=d.family, definition=body))
    print("ok")
asyncio.run(main())
"""

# Dies (os._exit, like SIGKILL: no cleanup) right after the pending pair is committed (6.20, 6.47)
CRASH_AFTER_PENDING = """
import asyncio, os, sys, uuid
from keyconnect_api.accounts import refresh, service
real = refresh._write_pending
async def write_then_die(*a, **k):
    await real(*a, **k)
    os._exit(9)
refresh._write_pending = write_then_die
asyncio.run(refresh.refresh_account(service.get(), uuid.UUID(sys.argv[1])))
"""


LAST: dict[str, float] = {}


# Two workers, each on its own DB connection; the second asks for the row lock the moment the first's
# provider call goes out (6.19)
TWO_WORKERS = """
import asyncio, sys, uuid
from keyconnect_api.accounts import refresh, service
async def main():
    deps = service.get()
    aid = uuid.UUID(sys.argv[1])
    calling = asyncio.Event()
    real = deps.provider.refresh
    async def spy(*a, **k):
        calling.set()
        return await real(*a, **k)
    deps.provider.refresh = spy
    first = asyncio.create_task(refresh.refresh_account(deps, aid))
    await calling.wait()
    second = asyncio.create_task(refresh.refresh_account(deps, aid))
    print(await first, await second)
asyncio.run(main())
"""


def _refresh(aid: str, alerts: list[str] | None = None) -> str:
    out, raised, now = _py(REFRESH, aid).split(" ")
    LAST["now"] = float(now)  # the worker's clock right after the attempt
    if alerts is not None:
        alerts.extend(a for a in raised.split(",") if a != "-")
    return out


def _state(aid: str) -> dict:
    return json.loads(_py(STATE, aid))


def _calls(fo, kind: str) -> list[dict]:
    return [c for c in fo.get("/_control/calls").json() if c["kind"] == kind]


def _claude(ben, fo) -> str:
    _, done = _login(ben, fo, f"acct-{uuid.uuid4().hex[:6]}")
    assert done.json()["status"] == "done", done.text
    return done.json()["account_id"]


def _deployment(litellm_admin, dep_id: str) -> dict:
    for d in litellm_admin["a"].get("/v1/model/info", params={"litellm_model_id": dep_id}).json()["data"]:
        if d["model_info"]["id"] == dep_id:
            return d
    raise AssertionError(f"deployment {dep_id} not in LiteLLM")


@pytest.fixture(scope="module")
def fault(fo):
    p = subprocess.run(
        [*COMPOSE_A, "port", "litellm-fault", "4000"], check=False, cwd=ROOT, capture_output=True, text=True
    )
    if p.returncode != 0 or not p.stdout.strip():
        pytest.skip("litellm-fault not running: start the stack with tests/integration/accounts_compose.yaml")
    c = httpx.Client(base_url=f"http://{p.stdout.strip().splitlines()[0]}", timeout=30)
    c.post("/_fault/reset")
    yield c
    c.post("/_fault/reset")
    c.close()


def _flat(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flat(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def _token_writes(fault, dep: str) -> list[dict]:
    return [
        c
        for c in fault.get("/_fault/calls").json()
        if c["path"] == "/model/update"
        and (c["body"] or {}).get("litellm_params", {}).get("api_key")
        and c["body"]["model_info"]["id"] == dep
    ]


def test_6_32_refresh_changes_only_the_token(ben, fo, fault, litellm_admin):
    aid = _claude(ben, fo)
    dep = _state(aid)["deployment_id"]
    before = _flat(_deployment(litellm_admin, dep))
    old = _state(aid)["secret"]["access"]
    assert _refresh(aid) == "refreshed"
    new = _state(aid)["secret"]["access"]
    assert new != old
    (w,) = _token_writes(fault, dep)  # LiteLLM never shows api_key back: the write itself is checked
    assert w["status"] == 200 and w["body"]["litellm_params"] == {"api_key": new}
    assert set(w["body"]["model_info"]) == {"id", "kc_token_expires"}
    after = _flat(_deployment(litellm_admin, dep))
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    noise = {"model_info.updated_at", "model_info.updated_by", "model_info.kc_token_expires"}
    assert changed - noise <= {"litellm_params.api_key"}, changed
    assert {k for k in before if k.startswith("model_info.kc_")} == {k for k in after if k.startswith("model_info.kc_")}
    assert before.get("litellm_params.rpm") == after.get("litellm_params.rpm")


def test_6_33_token_url_change_is_data_only(ben, fo):
    aid = _claude(ben, fo)
    _py(MOVE_TOKEN_URL, "https://fake-oauth:9443/v2/token")
    n = len(fo.get("/_control/calls").json())
    assert _refresh(aid) == "refreshed"
    new_aid = _claude(ben, fo)  # the unchanged app's login calls replayed
    assert _state(new_aid)["status"] == "active"
    paths = [c["path"] for c in fo.get("/_control/calls").json()[n:] if c["kind"] in ("code", "refresh")]
    assert paths and set(paths) == {"/v2/token"}, paths


def test_6_48_errors_classified(ben, fo):
    aid = _claude(ben, fo)
    fo.post("/_control/script", json={"kind": "refresh", "answers": [[0, {}], [429, {"error": "rate_limited"}]]})
    for i in range(2):
        assert _refresh(aid) == "retry"
        s = _state(aid)
        assert s["status"] == "active" and abs(s["next_refresh_at"] - LAST["now"] - 30 * 2**i) < 3, s
    fo.post("/_control/script", json={"kind": "refresh", "answers": [[400, {"error": "invalid_grant"}]]})
    assert _refresh(aid) == "needs_login"
    s = _state(aid)
    assert s["status"] == "needs_login" and s["next_refresh_at"] is None
    n = len(_calls(fo, "refresh"))
    assert _refresh(aid) == "skipped"
    assert len(_calls(fo, "refresh")) == n == 3


def test_6_56_client_errors_retry_not_login(ben, fo):
    aid = _claude(ben, fo)
    fo.post(
        "/_control/script",
        json={
            "kind": "refresh",
            "answers": [[401, {"error": "invalid_client"}], [400, {"error": "unauthorized_client"}]],
        },
    )
    alerts: list[list[str]] = []
    for i in range(2):
        alerts.append([])
        assert _refresh(aid, alerts[-1]) == "retry"
        s = _state(aid)
        assert s["status"] == "active" and abs(s["next_refresh_at"] - LAST["now"] - 30 * 2**i) < 3, s
    assert alerts == [["invalid_client:claude"], []]
    assert _refresh(aid) == "refreshed"  # script used up: normal behaviour again


def test_6_56_github_401_on_exchange_needs_login(ben, fo):
    aid = _copilot(ben, fo)
    fo.post("/_control/script", json={"kind": "exchange", "answers": [[401, {"message": "Bad credentials"}]]})
    assert _refresh(aid) == "needs_login"
    assert _state(aid)["status"] == "needs_login"


def _copilot(ben, fo) -> str:
    st = ben.post("/api/app/logins", json={"provider_id": "copilot"}).json()
    fo.post("/_control/device", json={"user_code": st["device"]["user_code"], "account": f"gh-{uuid.uuid4().hex[:6]}"})
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        r = ben.get(f"/api/app/logins/{st['login_id']}").json()
        if r["status"] == "done":
            return r["account_id"]
        time.sleep(1)
    raise AssertionError("copilot login did not finish")


def test_6_31_copilot_exchange_with_stored_github_token(ben, fo, litellm_admin):
    aid = _copilot(ben, fo)
    before = _state(aid)
    gh = before["secret"]["refresh"]
    n = len(_calls(fo, "exchange"))
    assert _refresh(aid) == "refreshed"
    ex = _calls(fo, "exchange")[n:]
    assert len(ex) == 1 and ex[0]["auth"].endswith(gh)
    after = _state(aid)
    assert after["ciphertext"] == before["ciphertext"]
    dep = _deployment(litellm_admin, after["deployment_id"])
    assert dep["litellm_params"].get("api_key") != gh
    p = subprocess.run(
        [*COMPOSE_A, "exec", "-T", "litellm", "sh", "-c", "ls -d ~/.config/litellm/github_copilot 2>/dev/null; true"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.stdout.strip() == ""


def test_6_19_single_flight_waiter_rereads(ben, fo):
    aid = _claude(ben, fo)
    # the lock covers the provider call AND the deployment write (LiteLLM /model/update ~3 s here), so run 1
    # keeps the whole hold under 10 s instead of a 9.9 s provider answer (recorded in the build log)
    for delay, expect_second in ((4.0, "fresh"), (10.1, "dropped")):
        fo.post("/_control/script", json={"kind": "refresh", "answers": [], "delay_s": delay})
        before = len(_calls(fo, "refresh"))
        assert _py(TWO_WORKERS, aid) == f"refreshed {expect_second}", delay
        assert len(_calls(fo, "refresh")) - before == 1
    fo.post("/_control/script", json={"kind": "refresh", "answers": [], "delay_s": 0})


def _restart_api() -> None:
    subprocess.run([*COMPOSE_A, "restart", "keyconnect-api"], cwd=ROOT, check=True, capture_output=True)

    def healthy() -> bool:
        p = subprocess.run(
            [*COMPOSE_A, "ps", "--format", "{{.Health}}", "keyconnect-api"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        return p.stdout.strip() == "healthy"

    assert wait_until(healthy, timeout=90, interval=1)


def test_6_20_6_47_pending_pair_survives_a_crash(ben, fo):
    aid = _claude(ben, fo)
    stored = _state(aid)["secret"]
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", CRASH_AFTER_PENDING, aid],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 9, p.stderr[-1000:]
    s = _state(aid)
    assert s["pending"] and s["secret"] == stored  # killed before the stored pair was replaced
    # the fake rotated: the stored refresh token is now invalid; only the pending pair works
    n = len(_calls(fo, "refresh"))
    _restart_api()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and _state(aid)["pending"]:
        time.sleep(1)
    s = _state(aid)
    assert not s["pending"] and s["status"] == "active", s
    assert s["secret"] != stored
    assert len(_calls(fo, "refresh")) - n <= 1
    assert _refresh(aid) == "refreshed"  # the adopted pair's refresh token is the live one
    assert _state(aid)["status"] == "active"


def test_6_57_failed_token_write_retries_until_expiry_then_succeeds(ben, fo, fault, clock):
    fo.post("/_control/script", json={"kind": "refresh", "answers": [], "expires_in": 3000})
    aid = _claude(ben, fo)  # the token LiteLLM holds has 50 min left
    fo.post("/_control/script", json={"kind": "refresh", "answers": [], "expires_in": 28800})
    s0 = _state(aid)
    dep, held_until = s0["deployment_id"], s0["now"] + 3000
    fault.post("/_fault", json={"path": "/model/update", "statuses": [500] * 40})
    assert _refresh(aid) == "refreshed"
    s = _state(aid)
    assert s["synced"] is False and abs(s["next_refresh_at"] - LAST["now"] - 30) < 3
    for backoff in (60, 120, 240, 480, 900):  # doubling, capped at 15 min
        n, due = len(_token_writes(fault, dep)), s["next_refresh_at"]
        clock.advance(due - s["now"] + 0.5)
        assert wait_until(lambda n=n: len(_token_writes(fault, dep)) > n, timeout=20, interval=1), backoff
        s = _state(aid)
        assert _token_writes(fault, dep)[-1]["status"] == 500 and s["status"] == "active"
        # the retry ran within one runner tick (5 s) of its due time and scheduled the next `backoff` later
        assert backoff <= s["next_refresh_at"] - due <= backoff + 7, (backoff, s["next_refresh_at"] - due)
    assert s["now"] < held_until
    clock.advance(held_until - s["now"] + 1)  # the held (old) token expired, the write still not through
    assert wait_until(lambda: _state(aid)["status"] == "refresh_failing", timeout=20, interval=1)
    assert ben.get("/api/app/accounts").json() and _state(aid)["synced"] is False
    writes = len(_token_writes(fault, dep))
    fault.post("/_fault/reset")
    s = _state(aid)
    clock.advance(s["next_refresh_at"] - s["now"] + 0.5)
    assert wait_until(lambda: _state(aid)["status"] == "active", timeout=20, interval=1)
    ok = _token_writes(fault, dep)
    assert len(ok) == 1 and ok[0]["status"] == 200 and writes > 0, ok
    assert ok[0]["body"]["litellm_params"] == {"api_key": _state(aid)["secret"]["access"]}
    assert set(ok[0]["body"]["model_info"]) == {"id", "kc_token_expires"}
    assert _state(aid)["synced"] is True


# One worker process: refreshes every account given at once, asked at `requested_at`; prints per job
# "outcome:seconds" (6.39)
BURST = """
import asyncio, sys, time, uuid
from keyconnect_api.accounts import refresh, service
async def main():
    deps = service.get()
    asked = float(sys.argv[1])
    async def one(aid):
        t0 = time.monotonic()
        out = await refresh.refresh_account(deps, uuid.UUID(aid), asked)
        return f"{out}:{time.monotonic() - t0:.2f}"
    print(" ".join(await asyncio.gather(*(one(a) for a in sys.argv[2:]))))
asyncio.run(main())
"""


def test_6_39_burst_refreshes_each_account_once(ben, fo):
    accounts = [_claude(ben, fo) for _ in range(20)]
    asked = _state(accounts[0])["now"]
    before = len(_calls(fo, "refresh"))
    cmd = [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", BURST, str(asked), *accounts]
    workers = [subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, text=True) for _ in range(10)]
    jobs = [j for w in workers for j in w.communicate(120)[0].split()]
    assert len(jobs) == 200
    outcomes = [j.split(":")[0] for j in jobs]
    assert outcomes.count("refreshed") == 20 and set(outcomes) <= {"refreshed", "fresh"}, outcomes
    assert max(float(j.split(":")[1]) for j in jobs) <= 10
    assert len(_calls(fo, "refresh")) - before == 20
