"""One-shot jobs run by compose before the services start (design D16).

`migrate` applies KeyConnect's schema (`alembic upgrade head` against KEYCONNECT_DATABASE_URL);
`model-map-init` writes the served model map base (D3, WP-gateway; still a no-op); `realm-cleanup` is the one-time
Keycloak cleanup of keyconnect-owns-membership run by realm-sync before the realm file (`identity.realm_cleanup`);
`membership <op> ...` runs one membership-service change (`identity.cli`, stack tests and operators);
`settings-export` prints this server's settings as a `seed.yaml` for another one (`seed.export`);
`admin-password [email]` prints a temporary password for the first or a locked-out realm admin
(`identity.admin_password`).
"""

import os
import sys

from .db.migrate import upgrade_head

JOBS = ("migrate", "model-map-init", "realm-cleanup", "membership", "admin-password", "settings-export")


def _migrate() -> int:
    url = os.environ.get("KEYCONNECT_DATABASE_URL")
    if not url:
        print("migrate: KEYCONNECT_DATABASE_URL is not set", file=sys.stderr)
        return 1
    upgrade_head(url)
    print("migrate: schema at head")
    return 0


def _realm_cleanup() -> int:
    import asyncio

    import httpx

    from .identity import realm_cleanup

    need = ("KEYCLOAK_URL", "KEYCLOAK_USER", "KEYCLOAK_PASSWORD")
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        print(f"realm-cleanup: {', '.join(missing)} not set", file=sys.stderr)
        return 1

    async def run() -> dict[str, int]:
        async with httpx.AsyncClient(timeout=30) as http:
            return await realm_cleanup.cleanup(
                http,
                os.environ["KEYCLOAK_URL"].rstrip("/"),
                os.environ.get("KEYCLOAK_REALM", "keyconnect"),
                os.environ["KEYCLOAK_USER"],
                os.environ["KEYCLOAK_PASSWORD"],
            )

    print(f"realm-cleanup: {asyncio.run(run())}")
    return 0


def _membership(argv: list[str]) -> int:
    import asyncio
    import json

    from .errors import KeyConnectError
    from .identity import cli

    try:
        print(json.dumps(asyncio.run(cli.run(argv))))
    except KeyConnectError as e:
        print(json.dumps({"error": e.message, "status": e.status}), file=sys.stderr)
        return 1
    return 0


def _admin_password(argv: list[str]) -> int:
    import asyncio

    from .errors import KeyConnectError
    from .identity import admin_password
    from .security import runtime

    async def run() -> dict[str, object]:
        return await admin_password.run(runtime.get(), argv)

    try:
        r = asyncio.run(run())
    except KeyConnectError as e:
        print(f"admin-password: {e.message}", file=sys.stderr)
        return 1
    print(f"Sign in at {r['sign_in']}")
    print(f"  email:              {r['email']}")
    print(f"  temporary password: {r['temporary_password']}")
    print("You choose your own password at the first sign-in. This password is not shown again.")
    return 0


def _settings_export() -> int:
    import asyncio

    from . import seed

    print(asyncio.run(seed.export()), end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "membership":
        return _membership(args[1:])
    if args and args[0] == "admin-password":
        return _admin_password(args[1:])
    if len(args) != 1 or args[0] not in JOBS:
        print(f"usage: python -m keyconnect_api.jobs {{{'|'.join(JOBS)}}}", file=sys.stderr)
        return 2
    if args[0] == "migrate":
        return _migrate()
    if args[0] == "realm-cleanup":
        return _realm_cleanup()
    if args[0] == "settings-export":
        return _settings_export()
    print("model-map-init: no served model map yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
