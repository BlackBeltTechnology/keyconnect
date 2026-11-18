"""Runs INSIDE the litellm container (python -) against the real LiteLLM DB with the pinned code.

Exercises litellm.repositories.user_repository.UserRepository.upsert_user, the only place the
free SSO cap (5) is enforced, the same way ui_sso.insert_sso_user does (free_sso_user_creation scope).
Starts from an empty LiteLLM_UserTable (the caller resets it) and deletes what it created.
"""

import asyncio
import os

from litellm.repositories.user_repository import UserRepository, free_sso_user_creation
from prisma import Json, Prisma


class _Client:
    """The three members UserRepository uses from litellm.proxy.utils.PrismaClient."""

    def __init__(self, db: Prisma):
        self.db = db
        self.writer_db = db

    def tx(self):
        return self.db.tx()


async def main() -> None:
    db = Prisma(datasource={"url": os.environ["DATABASE_URL"]})
    await db.connect()
    repo = UserRepository(_Client(db))
    made: list[str] = []

    async def sso(uid: str, role: str = "proxy_admin"):
        with free_sso_user_creation(uid):
            row = await repo.upsert_user({"user_id": uid, "user_role": role, "sso_user_id": uid})
        if row is not None:
            made.append(uid)
        return row

    async def plain(uid: str, role: str, **extra):
        row = await repo.upsert_user({"user_id": uid, "user_role": role, **extra})
        made.append(uid)
        return row

    try:
        print(f"[cap] start billable={await repo.count_billable_users()}")
        # 5 rows of NON-admin roles, created outside the SSO scope (like /user/new, /team/member_add)
        for i, role in enumerate(["internal_user", "internal_user_viewer", "team", "customer", "internal_user"]):
            await plain(f"spike-plain-{i}", role)
        print(f"[cap] 5 non-admin rows -> billable={await repo.count_billable_users()}")
        r = await sso("spike-sso-admin-6")
        print(f"[cap] sso user #6 (5 non-admin rows exist) -> {'CREATED' if r else 'REFUSED'}")
        r = await sso("spike-plain-0")
        print(f"[cap] existing user re-login at cap -> {'ALLOWED' if r else 'REFUSED'}")
        await plain("spike-plain-5", "internal_user")
        print(
            "[cap] /user/new-style upsert at cap (no SSO scope) -> CREATED"
            f" billable={await repo.count_billable_users()}"
        )
        # SCIM-deactivated rows are the only rows not counted
        for uid in ["spike-plain-1", "spike-plain-2"]:
            await db.litellm_usertable.update(where={"user_id": uid}, data={"metadata": Json({"scim_active": False})})
        print(f"[cap] 2 rows scim_active=false -> billable={await repo.count_billable_users()}")
        r = await sso("spike-sso-admin-7")
        print(f"[cap] sso user at billable=4 -> {'CREATED' if r else 'REFUSED'}")
    finally:
        await db.litellm_usertable.delete_many(where={"user_id": {"in": made}})
        await db.disconnect()


asyncio.run(main())
