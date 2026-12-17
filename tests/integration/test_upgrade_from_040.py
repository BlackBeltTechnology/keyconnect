"""L2 upgrade from 0.4 (keyconnect-owns-membership 4.1, D8; membership "Upgrade keeps everyone's access").

Destructive for the slot, so opt-in (KC_UPGRADE_TEST=1, run alone): the slot is redeployed from the v0.4.0 tree
(a temporary git worktree), seeded the 0.4 way (Keycloak groups, `keyconnect.homeGroup`, `keyconnect-admin` realm
role granted in order, a disabled leaver, a user in two groups without a home group), then upgraded with this
tree's `deploy.sh upgrade` (backup first). After the upgrade nobody is locked out, the seat order is kept, the leaver
is suspended and the two-group user sees "You need an invite"; Keycloak's old roles and `kc-sync` are gone and an
existing user signs in without a verify-email step. Then the documented rollback (restore the pre-upgrade backup,
run the 0.4 images) brings 0.4 back. The slot is left down.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import kcmembership as members
import pytest
from kcstack import COMPOSE, ROOT, SLOT
from test_sync_events import admin_client
from test_web_session import signed_in

OLD = "v0.4.0"
NEED_INVITE = "You need an invite to join KeyConnect. Ask a group admin for an invite link."
pytestmark = pytest.mark.skipif(
    not os.environ.get("KC_UPGRADE_TEST"), reason="redeploys the slot from v0.4.0: set KC_UPGRADE_TEST=1, run alone"
)
IMAGES = ("api", "litellm", "keycloak", "backup")


def sh(*cmd: str, cwd: Path = ROOT, env: dict | None = None, timeout: int = 3600, check: bool = True):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, check=False)
    if check and r.returncode != 0:
        raise AssertionError(f"{' '.join(cmd)} failed ({r.returncode}):\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r


def stack(tree: Path, *args: str, env: dict, **kw):
    return sh(str(tree / "ops/test-stack.sh"), SLOT, *args, cwd=tree, env=env, **kw)


def build(tree: Path, tag: str) -> None:
    for img in IMAGES:
        ref = f"keyconnect-local/keyconnect-{img}:{tag}"
        sh("docker", "build", "-q", "-f", f"ops/{img}/Dockerfile", "-t", ref, ".", cwd=tree)
        sh("docker", "tag", ref, f"keyconnect/{img}:{tag}")


def old_py(code: str, env: dict, old: Path) -> str:
    r = stack(old, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", code, env=env)
    return r.stdout.strip().splitlines()[-1]


@pytest.fixture(scope="module")
def trees():
    work = Path(tempfile.mkdtemp(prefix="kc-upgrade-"))
    old = work / "old"
    sh("git", "worktree", "add", "--detach", str(old), OLD)
    shutil.copy(ROOT / "ops/.env", old / "ops/.env")  # the slot's secrets (untracked)
    yield old, work
    sh("git", "worktree", "remove", "--force", str(old), check=False)
    shutil.rmtree(work, ignore_errors=True)


def _age_key(env: dict) -> tuple[str, str]:
    out = sh(
        "docker",
        "run",
        "--rm",
        "--entrypoint",
        "age-keygen",
        f"keyconnect-local/keyconnect-backup:{env['KC_IMAGE_TAG']}",
    )
    identity = out.stdout
    recipient = next(ln.split(": ", 1)[1] for ln in (out.stdout + out.stderr).splitlines() if "public key" in ln)
    return identity, recipient.strip()


def _kc_user(kc, name: str, password: str, *groups: str, enabled: bool = True, home: str | None = None) -> str:
    rep = {
        "username": name,
        "enabled": True,
        "email": f"{name}@example.com",
        "emailVerified": False,  # 0.4 users were vetted by admins, not by mail: the cleanup verifies them
        "firstName": name.title(),
        "lastName": "Test",
        "credentials": [{"type": "password", "value": password, "temporary": False}],
    }
    if home:
        rep["attributes"] = {"keyconnect.homeGroup": [home]}
    r = kc.post("/users", json=rep)
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    for g in groups:
        kc.put(f"/users/{uid}/groups/{g}").raise_for_status()
    if not enabled:
        kc.put(f"/users/{uid}", json={"enabled": False}).raise_for_status()
    return uid


def test_upgrade_from_040_keeps_access_and_seat_order_then_rolls_back(trees):
    old, work = trees
    env = {**os.environ}
    sh(*COMPOSE[:2], "down", "-v", check=False)  # this slot only
    # ---- 0.4 stack, seeded the 0.4 way
    stack(old, "up", "--build", env=env, timeout=5400)
    identity, recipient = _age_key(env)
    (work / "identity.txt").write_text(identity)
    kc = _kc()
    tag = uuid.uuid4().hex[:5]
    gid = {}
    for name in ("platform", "data"):
        r = kc.post("/groups", json={"name": f"{name}-{tag}"})
        r.raise_for_status()
        gid[name] = r.headers["Location"].rsplit("/", 1)[1]
    pw = "Upgrade-pass-12345"
    role = kc.get("/roles/keyconnect-admin").json()
    ids = {
        "ana": _kc_user(kc, f"ana-{tag}", pw, gid["platform"], gid["data"], home=f"/platform-{tag}"),
        "cleo": _kc_user(kc, f"cleo-{tag}", pw, gid["data"]),
        "priya": _kc_user(kc, f"priya-{tag}", pw, gid["platform"], gid["data"]),
        "bob": _kc_user(kc, f"bob-{tag}", pw, gid["data"], enabled=False),
    }
    for n in ("adm1", "adm2"):  # granted in this order: adm1 holds the earlier seat
        ids[n] = _kc_user(kc, f"{n}-{tag}", pw, gid["platform"])
        kc.post(f"/users/{ids[n]}/role-mappings/realm", json=[role]).raise_for_status()
        time.sleep(2)
    # the 0.4 mirror catches up (event listener, then one full sync as the 5-minute backstop)
    old_py("import asyncio; from keyconnect_api.identity import service; asyncio.run(service.get().full())", env, old)
    seats_before = old_py(
        "import asyncio; from sqlalchemy import select; from keyconnect_api.db.models import User;"
        "from keyconnect_api.identity import store\n"
        "async def m():\n"
        "  async with store.sessions()() as s:\n"
        "    r = await s.execute(select(User.id).where(User.is_admin).order_by(User.admin_granted_at, User.id))\n"
        "    print(list(r.scalars()))\n"
        "asyncio.run(m())",
        env,
        old,
    )
    assert json.loads(seats_before.replace("'", '"')) == [ids["adm1"], ids["adm2"]]

    # ---- upgrade with this tree's deploy.sh (backup first)
    build(ROOT, env["KC_IMAGE_TAG"])
    secrets = ROOT / "ops/.env"  # test-stack.sh reads the recipient from it: this run's key, put back afterwards
    kept = secrets.read_text()
    secrets.write_text(
        "".join(
            f"BACKUP_AGE_RECIPIENT={recipient}\n" if ln.startswith("BACKUP_AGE_RECIPIENT=") else ln + "\n"
            for ln in kept.splitlines()
        )
    )
    try:
        upgraded = sh(str(ROOT / "ops/test-stack.sh"), SLOT, "deploy", "upgrade", env=env, timeout=5400)
    finally:
        secrets.write_text(kept)
    assert "without a home group" in upgraded.stdout + upgraded.stderr  # the 0006 report in the migrate log

    show = {n: members.show(uid) for n, uid in ids.items()}
    assert show["ana"]["home_group"] == gid["platform"] and show["ana"]["ask_groups"] == [gid["data"]]
    assert show["cleo"]["home_group"] == gid["data"]
    assert show["adm1"]["admin"] and show["adm2"]["admin"]
    assert show["bob"]["status"] == "suspended"
    assert show["priya"]["home_group"] is None
    order = sh(
        *COMPOSE,
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "postgres",
        "-d",
        "keyconnect",
        "-Atc",
        "select user_id from roles where role = 'keyconnect-admin' order by granted_at, user_id",
    ).stdout.split()
    assert order[:2] == [ids["adm1"], ids["adm2"]]
    kc = _kc()
    assert kc.get("/roles/keyconnect-admin").status_code == 404
    assert kc.get("/clients", params={"clientId": "kc-sync"}).json() == []
    assert kc.get(f"/users/{ids['ana']}").json()["emailVerified"] is True
    ana = signed_in({"username": f"ana-{tag}", "password": pw})  # no verify-email step
    me = ana.get("/api/web/me").json()
    assert me["group"]["id"] == gid["platform"]
    adm = signed_in({"username": f"adm1-{tag}", "password": pw})
    assert adm.get("/api/web/me").json()["is_admin"] is True
    priya = signed_in({"username": f"priya-{tag}", "password": pw})
    r = priya.get("/api/web/accounts")
    assert r.status_code == 403 and r.json()["error"]["message"] == NEED_INVITE

    # ---- documented rollback: restore the pre-upgrade backup, run the 0.4 images
    ts = sh(*COMPOSE, "run", "--rm", "--no-deps", "-T", "--entrypoint", "sh", "backup", "-c", "ls /backups").stdout
    stamps = sorted({f.split("-", 1)[1].split(".")[0] for f in ts.split() if f.endswith(".dump.age")})
    assert stamps, ts
    sh(*COMPOSE, "stop", "proxy", "litellm", "litellm-b", "keyconnect-api", "api-b", "keycloak", "backup", check=False)
    for db in ("litellm", "keyconnect", "keycloak"):
        sh(
            *COMPOSE,
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "-v",
            f"{work / 'identity.txt'}:/identity:ro",
            "--entrypoint",
            "sh",
            "backup",
            "-c",
            f"set -o pipefail; age -d -i /identity /backups/{db}-{stamps[-1]}.dump.age"
            " | pg_restore -U postgres -d " + db + " --clean --if-exists --exit-on-error",
        )
    build(old, env["KC_IMAGE_TAG"])
    stack(old, "deploy", "up", env=env, timeout=5400)
    kc = _kc()
    assert kc.get("/roles/keyconnect-admin").status_code == 200  # the realm as it was, with its holders
    holders = {u["id"] for u in kc.get("/roles/keyconnect-admin/users").json()}
    assert {ids["adm1"], ids["adm2"]} <= holders
    assert (
        signed_in({"username": f"ana-{tag}", "password": pw}).get("/api/web/me").json()["group"]["id"]
        == gid["platform"]
    )
    stack(old, "down", "-v", env=env, check=False)


def _kc():
    return admin_client({"KC_BOOTSTRAP_ADMIN_PASSWORD": _secret("KC_BOOTSTRAP_ADMIN_PASSWORD")})


def _secret(name: str) -> str:
    for line in (ROOT / "ops/.env").read_text().splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1]
    raise KeyError(name)
