"""`python -m keyconnect_api.jobs membership <op> ...`: the membership service from inside a keyconnect-api container.

For the stack tests (they set up people and groups through it) and for operators with shell access to the container
(they already hold the database and LiteLLM credentials). Every op is one membership-service call: same checks,
effects and audit as the plugin, with actor and source "cli". Prints one JSON object.

  user <id> [--email E] [--name N]     the record a sign-in creates (email stored as verified)
  group-create <name> | group-ensure <name> | group-rename <id> <name> | group-delete <id>
  home <user> <group|->                set or remove the home group
  ask-add <user> <group> | ask-remove <user> <group>
  grant <user> <role> | revoke <user> <role>
  suspend <user> | restore <user>
  rules <group> <json>
  show <user>
"""

import argparse
import json
from typing import Any

from sqlalchemy import func, select

from ..db.models import Group, User
from ..errors import Code, KeyConnectError
from . import service, store
from .membership import Actor

CLI = Actor("cli", "cli")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="keyconnect_api.jobs membership")
    sub = p.add_subparsers(dest="op", required=True)
    u = sub.add_parser("user")
    u.add_argument("user")
    u.add_argument("--email")
    u.add_argument("--name")
    sub.add_parser("group-create").add_argument("name")
    sub.add_parser("group-ensure").add_argument("name")  # the live group of that name, created when missing
    r = sub.add_parser("group-rename")
    r.add_argument("group")
    r.add_argument("name")
    sub.add_parser("group-delete").add_argument("group")
    for op in ("home", "ask-add", "ask-remove"):
        a = sub.add_parser(op)
        a.add_argument("user")
        a.add_argument("group")
    for op in ("grant", "revoke"):
        a = sub.add_parser(op)
        a.add_argument("user")
        a.add_argument("role")
    for op in ("suspend", "restore", "show"):
        sub.add_parser(op).add_argument("user")
    a = sub.add_parser("rules")
    a.add_argument("group")
    a.add_argument("rules")
    return p


async def run(argv: list[str]) -> dict[str, Any]:
    a = _parser().parse_args(argv)
    svc = service.membership()
    match a.op:
        case "user":
            await svc.signed_in(a.user, email=a.email, email_verified=True, name=a.name, username=a.user)
            return {"user": a.user}
        case "group-create":
            return {"group": await svc.create_group(CLI, a.name)}
        case "group-ensure":
            async with svc.sessions() as s:
                q = select(Group.id).where(func.lower(Group.name) == a.name.lower(), Group.deleted_at.is_(None))
                found = (await s.execute(q)).scalar_one_or_none()
            return {"group": found or await svc.create_group(CLI, a.name)}
        case "group-rename":
            await svc.rename_group(CLI, a.group, a.name)
        case "group-delete":
            return {"members": await svc.delete_group(CLI, a.group)}
        case "home":
            await svc.set_home(CLI, a.user, None if a.group == "-" else a.group)
        case "ask-add":
            await svc.add_ask_only(CLI, a.user, a.group)
        case "ask-remove":
            await svc.remove_ask_only(CLI, a.user, a.group)
        case "grant":
            await svc.grant(CLI, a.user, a.role)
        case "revoke":
            await svc.remove_role(CLI, a.user, a.role)
        case "suspend":
            await svc.suspend(CLI, a.user)
        case "restore":
            await svc.restore(CLI, a.user)
        case "rules":
            return {"rules": await svc.set_rules(CLI, a.group, json.loads(a.rules))}
    if a.op in ("show", "home", "ask-add", "ask-remove", "grant", "revoke", "suspend", "restore"):
        async with svc.sessions() as s:
            if await s.get(User, a.user) is None:
                raise KeyConnectError(404, Code.NOT_FOUND, "Person not found")
            return {"user": a.user, **(await store.snapshot(s, a.user)).describe()}
    return {"ok": True}
