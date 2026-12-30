"""`python -m keyconnect_api.jobs admin-password [email] [--name N] [--replace] [--lost-second-check]`: a
temporary password for a realm admin, from inside a keyconnect-api container (group-admins-and-admin-plugin D5).

KeyConnect sends no confirmation or reset mails, so the operator, who has a shell on the server, vouches for the
email. Without an email it takes KEYCONNECT_FIRST_ADMIN_EMAIL.

- No account with this email: one is made with a confirmed email. Its first sign-in becomes realm admin while no
  active realm admin exists (`MembershipService.signed_in`).
- A confirmed account: gets a new temporary password (an admin who forgot theirs). Passkeys and the authenticator app
  stay, unless `--lost-second-check`: then they are removed and the next sign-in sets up a new one.
- An unconfirmed account (anyone can sign up with any email): refused. `--replace` deletes it, with whatever password
  or passkey its maker set, and makes a new one.
"""

import argparse
from typing import Any

import httpx

from .. import audit
from ..errors import Code, KeyConnectError
from ..plugin import kc_users
from ..security import runtime
from ..security.oidc import KeycloakUnavailable


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="keyconnect_api.jobs admin-password")
    p.add_argument("email", nargs="?")
    p.add_argument("--name", default="")  # empty: Keycloak asks for it at the first sign-in
    p.add_argument("--replace", action="store_true")
    p.add_argument("--lost-second-check", action="store_true")
    return p


async def run(rt: runtime.Runtime, argv: list[str]) -> dict[str, Any]:
    a = _parser().parse_args(argv)
    email = (a.email or rt.settings.first_admin_email).strip()
    if "@" not in email:
        raise KeyConnectError(422, Code.BAD_REQUEST, "Give an email, or set KEYCONNECT_FIRST_ADMIN_EMAIL")
    password = kc_users.temporary_password()
    try:
        found = await kc_users.get_by_email(rt, email)
        if found and not found.get("emailVerified"):
            if not a.replace:
                raise KeyConnectError(
                    409,
                    Code.CONFLICT,
                    f"Someone signed up as {email} and the email is not confirmed, so it may not be the admin. "
                    "Run again with --replace to delete that account and make a new one.",
                )
            await kc_users.delete_user(rt, str(found["id"]))
            found = None
        if found:
            user_id, made = str(found["id"]), False
            await kc_users.set_temporary_password(rt, user_id, password)
            if a.lost_second_check:
                await kc_users.remove_second_checks(rt, user_id)
        else:
            user_id, made = await kc_users.create_user(rt, email=email, name=a.name, password=password), True
    except (KeycloakUnavailable, httpx.HTTPError) as e:
        raise KeyConnectError(503, Code.UNAVAILABLE, f"Keycloak did not answer ({e})") from e
    async with rt.db() as session:
        audit.record(
            session,
            actor="cli",
            action="user.temporary_password",
            source="cli",
            object_type="user",
            object_id=user_id,
            after={"temporary": True, "account_created": made, "second_check_removed": a.lost_second_check},
        )
        await session.commit()
    return {"email": email, "temporary_password": password, "account_created": made, "sign_in": rt.settings.origin}
