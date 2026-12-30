"""L2 seam into KeyConnect's membership records (keyconnect-owns-membership): every change runs
`python -m keyconnect_api.jobs membership <op>` in the slot's keyconnect-api container, i.e. the membership service
with its checks, effects (LiteLLM keys and teams, sharing, accounts, redis-kc) and audit (source "cli").

Keycloak only holds accounts now: create the Keycloak user (to sign in), then `user()` its KeyConnect record (what
the first sign-in creates) and place it with `join()` (first group = home group, later ones ask-only), `grant()`...
"""

import json
import subprocess

from kcstack import COMPOSE, ROOT

ADMIN, GROUP_ADMIN = "keyconnect-admin", "keyconnect-group-admin"


class MembershipError(RuntimeError):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.message, self.status = message, status


def cli(*args: str, service: str = "keyconnect-api") -> dict:
    r = subprocess.run(
        [*COMPOSE, "exec", "-T", service, "/venv/bin/python", "-m", "keyconnect_api.jobs", "membership", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if r.returncode != 0:
        try:
            err = json.loads(r.stderr.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise RuntimeError(f"membership {' '.join(args)} failed: {r.stderr[-1500:]}") from None
        raise MembershipError(err["error"], err["status"])
    return json.loads(r.stdout.strip().splitlines()[-1])


def group(name: str) -> str:
    return cli("group-create", name)["group"]


def rename(gid: str, name: str) -> None:
    cli("group-rename", gid, name)


def delete_group(gid: str) -> list[str]:
    return cli("group-delete", gid)["members"]


def user(uid: str, email: str | None = None, name: str | None = None) -> None:
    args = ["user", uid]
    if email:
        args += ["--email", email]
    if name:
        args += ["--name", name]
    cli(*args)


def show(uid: str) -> dict:
    return cli("show", uid)


def home(uid: str, gid: str | None) -> dict:
    known(uid)
    return cli("home", uid, gid or "-")


def _account(uid: str) -> dict:
    """The Keycloak account (bootstrap admin of the slot): what a first sign-in would bring (name, email)."""
    import httpx
    from kcstack import KEYCLOAK_ADMIN

    secrets = dict(ln.split("=", 1) for ln in (ROOT / "ops/.env").read_text().splitlines() if "=" in ln)
    tok = httpx.post(
        f"{KEYCLOAK_ADMIN}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": secrets.get("KC_BOOTSTRAP_ADMIN_USERNAME", "bootstrap-admin"),
            "password": secrets["KC_BOOTSTRAP_ADMIN_PASSWORD"],
        },
    ).json()["access_token"]
    r = httpx.get(f"{KEYCLOAK_ADMIN}/admin/realms/keyconnect/users/{uid}", headers={"Authorization": f"Bearer {tok}"})
    return r.json() if r.status_code == 200 else {}


def known(uid: str) -> dict:
    """The person's record, created first (as their first sign-in would, from the Keycloak account) when missing."""
    try:
        return show(uid)
    except MembershipError as e:
        if e.status != 404:
            raise
    acc = _account(uid)
    name = " ".join(p for p in (acc.get("firstName"), acc.get("lastName")) if p) or None
    user(uid, acc.get("email") if acc.get("emailVerified") else None, name)
    return show(uid)


def join(uid: str, gid: str) -> dict:
    """The first group is the home group, later ones are ask-only (what a realm admin does in the plugin)."""
    if known(uid).get("home_group"):
        return cli("ask-add", uid, gid)
    return home(uid, gid)


def leave(uid: str, gid: str) -> dict:
    if show(uid).get("home_group") == gid:
        return home(uid, None)
    return cli("ask-remove", uid, gid)


def grant(uid: str, role: str = ADMIN) -> dict:
    known(uid)
    return cli("grant", uid, role)


def revoke(uid: str, role: str = ADMIN) -> dict:
    return cli("revoke", uid, role)


def drop_admin(uid: str) -> None:
    """Remove the realm admin role unless it is the last active one ("Appoint another admin first")."""
    try:
        revoke(uid)
    except MembershipError as e:
        if e.status != 409:
            raise


def clear_admins() -> None:
    """Test reset: no KeyConnect admin at all (the lockout guard forbids this through the service, so straight in
    the table); the next reconcile frees their LiteLLM seats."""
    subprocess.run(
        [
            *COMPOSE,
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "postgres",
            "-d",
            "keyconnect",
            "-c",
            "delete from roles where role = 'keyconnect-admin'",
        ],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )


def suspend(uid: str) -> dict:
    return cli("suspend", uid)


def restore(uid: str) -> dict:
    return cli("restore", uid)


def rules(gid: str, value: dict) -> dict:
    return cli("rules", gid, json.dumps(value))
