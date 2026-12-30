"""redis-kc mirror of the membership store (identity: "Model requests use the synced group membership").

Durable keys `kc:user:{id}`, `kc:group:{g}:members`, `kc:group:{g}:rules` are written on every change in
one MULTI/EXEC with `INCR kc:mirror:version`, then `kc:chan:membership` is published. `rehydrate` rewrites
them all from the membership records at start and sets `kc:mirror:ready` (until then replicas are not ready).
"""

import json
import time
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.events import Channel, publish_payload
from keyconnect_plugin.ledger import client as ledger_client
from keyconnect_plugin.ledger import keys
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Group, GroupSharingRules, Membership, Role, User
from . import rules as sharing_rules
from .store import ADMIN, State


def _user_fields(s: State) -> dict[Any, str]:
    """The `kc:user:*` hash the gateway plugin reads (unchanged shape: "one" with a home group, else "none")."""
    return {
        "group_id": s.home or "",
        "group_state": "one" if s.home else "none",
        "enabled": "1" if s.active else "0",
        "is_admin": "1" if s.admin else "0",
    }


async def write_user(r: aioredis.Redis, u: User, state: State, old_group: str | None) -> int:
    """Mirror one user's membership records; returns the new mirror version."""
    fields = _user_fields(state)
    async with r.pipeline(transaction=True) as p:
        p.hset(keys.user(user_id=u.id), mapping=fields)
        if old_group and old_group != fields["group_id"]:
            p.srem(keys.group_members(group_id=old_group), u.id)
        if fields["group_id"]:
            p.sadd(keys.group_members(group_id=fields["group_id"]), u.id)
        p.incr(keys.mirror_version())
        res = await p.execute()
    version = int(res[-1])
    await ledger_client.publish(
        r, Channel.MEMBERSHIP, publish_payload(user_id=u.id, group_id=fields["group_id"], mirror_version=version)
    )
    return version


async def write_rules(r: aioredis.Redis, group_id: str, rules: dict[str, Any]) -> None:
    async with r.pipeline(transaction=True) as p:
        p.set(keys.group_rules(group_id=group_id), json.dumps(rules, sort_keys=True))
        p.incr(keys.mirror_version())
        res = await p.execute()
    await ledger_client.publish(r, Channel.MEMBERSHIP, publish_payload(group_id=group_id, mirror_version=int(res[-1])))


async def drop_group(r: aioredis.Redis, group_id: str) -> None:
    async with r.pipeline(transaction=True) as p:
        p.delete(keys.group_members(group_id=group_id), keys.group_rules(group_id=group_id))
        p.incr(keys.mirror_version())
        await p.execute()


async def rehydrate(r: aioredis.Redis, session: AsyncSession) -> int:
    """Rewrite every membership key from Postgres, then mark the mirror ready. Returns users written."""
    users = (await session.execute(select(User))).scalars().all()
    homes = dict(
        (await session.execute(select(Membership.user_id, Membership.group_id).where(Membership.kind == "home"))).all()
    )
    admins = set((await session.execute(select(Role.user_id).where(Role.role == ADMIN))).scalars())
    groups = (await session.execute(select(Group).where(Group.deleted_at.is_(None)))).scalars().all()
    stored = {g.group_id: g.rules for g in (await session.execute(select(GroupSharingRules))).scalars()}
    stale = [k async for k in r.scan_iter(match="kc:group:*:members")]
    async with r.pipeline(transaction=True) as p:
        if stale:
            p.delete(*stale)
        for u in users:
            fields = _user_fields(State(home=homes.get(u.id), active=u.status == "active", admin=u.id in admins))
            p.hset(keys.user(user_id=u.id), mapping=fields)
            if fields["group_id"]:
                p.sadd(keys.group_members(group_id=fields["group_id"]), u.id)
        for g in groups:
            p.set(
                keys.group_rules(group_id=g.id),
                json.dumps({**sharing_rules.DEFAULTS, **stored.get(g.id, {})}, sort_keys=True),
            )
        p.incr(keys.mirror_version())
        p.set(keys.mirror_ready(), str(int(time.time() * 1000)))
        await p.execute()
    return len(users)
