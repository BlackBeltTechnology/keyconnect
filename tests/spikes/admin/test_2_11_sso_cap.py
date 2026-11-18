"""Spike 2.11: what LiteLLM 1.109.1's free SSO cap counts, which operations create LiteLLM user rows
(each one counts toward the cap), and which UI login routes exist and answer.

The cap itself (UserRepository.upsert_user under free_sso_user_creation) is exercised against the
real LiteLLM database inside the litellm container (cap_probe.py). A full browser SSO round trip
against Keycloak is not run here (no realm/client yet).
"""

import pathlib
import subprocess

import httpx
import pytest
from kcstack import COMPOSE, LITELLM, ROOT

pytestmark = pytest.mark.spike

HERE = pathlib.Path(__file__).parent


def _users(a) -> set[str]:
    d = a.get("/user/list", params={"page_size": 100}).json()
    return {u["user_id"] for u in d["users"]}


def _reset_users(a):
    ids = list(_users(a))
    if ids:
        a.post("/user/delete", json={"user_ids": ids})
    assert _users(a) == set()


def test_which_operations_create_user_rows(litellm_admin, master_key):
    a = litellm_admin["a"]
    _reset_users(a)
    created: dict[str, set[str]] = {}

    before = _users(a)
    team = a.post("/team/new", json={"team_alias": "spike-cap"}).json()["team_id"]
    created["/team/new (master key)"] = _users(a) - before

    before = _users(a)
    key = a.post("/key/generate", json={"team_id": team, "metadata": {"kc_user": "u1"}}).json()["key"]
    created["/key/generate team key"] = _users(a) - before

    before = _users(a)
    a.post("/model/new", json={"model_name": "spike-cap-m", "litellm_params": {"model": "openai/x", "api_key": "x"}})
    created["/model/new"] = _users(a) - before

    before = _users(a)
    r = httpx.post(
        f"{LITELLM['a']}/login",
        data={"username": "admin", "password": master_key},
        follow_redirects=False,
        timeout=30,
    )
    created[f"POST /login master key (HTTP {r.status_code})"] = _users(a) - before

    before = _users(a)
    r = httpx.post(f"{LITELLM['a']}/v2/login", json={"username": "admin", "password": master_key}, timeout=30)
    created[f"POST /v2/login master key (HTTP {r.status_code})"] = _users(a) - before

    for op, ids in created.items():
        print(f"\n[user rows] {op}: +{sorted(ids)}")
    rows = a.get("/user/list", params={"page_size": 100}).json()["users"]
    print("[user rows] final:", [(u["user_id"], u["user_role"]) for u in rows])

    a.post("/key/delete", json={"keys": [key]})
    a.post("/team/delete", json={"team_ids": [team]})
    a.post("/model/delete", json={"id": "spike-cap-m"})
    assert created["/key/generate team key"] == set()
    # stock config: the master-key caller (default_user_id) is auto-added as team admin -> a user row
    assert created["/team/new (master key)"] <= {"default_user_id"}
    assert "default_user_id" in {u["user_id"] for u in rows}


def _spike_overlay_up() -> bool:
    return httpx.get(f"{LITELLM['b']}/get_image", timeout=10).headers.get("content-length") == "69"


def test_replica_b_native_settings(litellm_admin, master_key):
    """Replica b runs spike-config-b.yaml (ops/compose.spike-3.yaml): disable_env_credential_login +
    disable_auto_add_proxy_admin_to_teams. Replica a is stock."""
    if not _spike_overlay_up():
        pytest.skip("needs ops/compose.spike-3.yaml")
    a = litellm_admin["a"]
    b = httpx.Client(base_url=LITELLM["b"], headers=a.headers, timeout=30)
    _reset_users(a)
    team = b.post("/team/new", json={"team_alias": "spike-cap-b"}).json()["team_id"]
    rows_after_team = _users(a)
    print(f"\n[b] /team/new (master key) user rows: {sorted(rows_after_team)}")
    r1 = httpx.post(f"{LITELLM['b']}/login", data={"username": "admin", "password": master_key}, follow_redirects=False)
    r2 = httpx.post(f"{LITELLM['b']}/v2/login", json={"username": "admin", "password": master_key})
    r3 = b.get("/key/list")  # master key as API bearer still works
    print(
        f"[b] POST /login master key -> {r1.status_code} cookie={'token=' in r1.headers.get('set-cookie', '')}"
        f" {r1.text[:120]!r}"
    )
    print(f"[b] POST /v2/login master key -> {r2.status_code} {r2.text[:120]!r}")
    print(f"[b] GET /key/list Bearer master key -> {r3.status_code}")
    b.post("/team/delete", json={"team_ids": [team]})
    assert rows_after_team == set()
    assert r1.status_code in (401, 403) and "token=" not in r1.headers.get("set-cookie", "")
    assert r2.status_code in (401, 403)
    assert r3.status_code == 200


def test_ui_login_routes(master_key):
    """Every route that can mint a LiteLLM UI session (or a key) without the gate."""
    base = LITELLM["a"]
    probes = [
        ("POST", "/login", {"data": {"username": "admin", "password": "wrong"}}),
        ("POST", "/v2/login", {"json": {"username": "admin", "password": "wrong"}}),
        ("POST", "/v3/login", {"json": {"username": "admin", "password": "wrong"}}),
        ("POST", "/v3/login/exchange", {"json": {"code": "x"}}),
        ("GET", "/fallback/login", {}),
        ("GET", "/sso/key/generate", {}),
        ("GET", "/sso/callback", {}),
        ("GET", "/sso/saml/login", {}),
        ("POST", "/sso/cli/start", {}),
        ("GET", "/sso/debug/login", {}),
        ("GET", "/onboarding/get_token", {"params": {"invite_link": "x"}}),
        ("POST", "/onboarding/claim_token", {"json": {"invitation_link": "x", "user_id": "x", "password": "x"}}),
        ("GET", "/.well-known/litellm-ui-config", {}),
        ("GET", "/get/ui_settings", {}),
        ("GET", "/ui/", {}),
    ]
    seen = {}
    for method, path, kw in probes:
        r = httpx.request(method, f"{base}{path}", follow_redirects=False, timeout=30, **kw)
        seen[path] = r.status_code
        print(f"[ui routes] {method} {path} -> {r.status_code} {r.headers.get('location', '')[:80]} {r.text[:90]!r}")
    # master key at the password form mints a UI session cookie
    r = httpx.post(f"{base}/login", data={"username": "admin", "password": master_key}, follow_redirects=False)
    print(
        f"[ui routes] POST /login master key -> {r.status_code}"
        f" set-cookie={'token=' in r.headers.get('set-cookie', '')}"
    )
    assert r.status_code == 303 and "token=" in r.headers.get("set-cookie", "")
    # a virtual key is not accepted as a UI password
    assert seen["/login"] in (401, 403)


def test_free_sso_cap_counts_every_user_row(litellm_admin):
    """Run cap_probe.py inside the litellm container against the real DB with the pinned code."""
    a = litellm_admin["a"]
    _reset_users(a)
    script = (HERE / "cap_probe.py").read_text()
    r = subprocess.run(
        [*COMPOSE, "exec", "-T", "litellm", "python", "-"],
        input=script,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    out = [line for line in r.stdout.splitlines() if line.startswith("[cap]")]
    print("\n" + "\n".join(out) + ("\n" + r.stderr[-1500:] if r.returncode else ""))
    assert r.returncode == 0
    assert "[cap] sso user #6 (5 non-admin rows exist) -> REFUSED" in out
    assert "[cap] existing user re-login at cap -> ALLOWED" in out
    assert "[cap] 5 non-admin rows -> billable=5" in out  # role is irrelevant: every row counts
    assert "[cap] /user/new-style upsert at cap (no SSO scope) -> CREATED billable=6" in out
    assert "[cap] 2 rows scim_active=false -> billable=4" in out  # only SCIM-deactivated rows are free
    assert "[cap] sso user at billable=4 -> CREATED" in out
    _reset_users(a)
