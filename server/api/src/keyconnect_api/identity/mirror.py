"""redis-kc mirror of the membership store (identity: "Model requests use the synced group membership").

Durable keys `kc:user:{id}`, `kc:group:{g}:members`, `kc:group:{g}:rules` are written on every change in
one MULTI/EXEC with `INCR kc:mirror:version`, then `kc:chan:membership` is published. `rehydrate` rewrites
them all from Postgres at start and sets `kc:mirror:ready` (until then replicas are not ready).
"""

import json
import time
from typing import Any

import redis.asyncio as aioredis
from keyconnect_plugin.events import Channel, publish_payload
from keyconnect_plugin.ledger import keys
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Group, GroupSharingRules, User
from . import rules as sharing_rules


def _user_fields(u: User) -> dict[Any, str]:
    return {
        "group_id": u.group_id or "" if u.group_state == "one" else "",
        "group_state": u.group_state,
        "enabled": "1" if u.enabled else "0",
        "is_admin": "1" if u.is_admin else "0",
    }


async def write_user(r: aioredis.Redis, u: User, old_group: str | None) -> int:
    """Mirror one user's membership; returns the new mirror version."""
    fields = _user_fields(u)
    async with r.pipeline(transaction=True) as p:
        p.hset(keys.user(user_id=u.id), mapping=fields)
        if old_group and old_group != fields["group_id"]:
            p.srem(keys.group_members(group_id=old_group), u.id)
        if fields["group_id"]:
            p.sadd(keys.group_members(group_id=fields["group_id"]), u.id)
        p.incr(keys.mirror_version())
        res = await p.execute()
    version = int(res[-1])
    await r.publish(
        Channel.MEMBERSHIP, publish_payload(user_id=u.id, group_id=fields["group_id"], mirror_version=version)
    )
    return version


async def write_rules(r: aioredis.Redis, group_id: str, rules: dict[str, Any]) -> None:
    async with r.pipeline(transaction=True) as p:
        p.set(keys.group_rules(group_id=group_id), json.dumps(rules, sort_keys=True))
        p.incr(keys.mirror_version())
        res = await p.execute()
    await r.publish(Channel.MEMBERSHIP, publish_payload(group_id=group_id, mirror_version=int(res[-1])))


async def drop_group(r: aioredis.Redis, group_id: str) -> None:
    async with r.pipeline(transaction=True) as p:
        p.delete(keys.group_members(group_id=group_id), keys.group_rules(group_id=group_id))
        p.incr(keys.mirror_version())
        await p.execute()


async def rehydrate(r: aioredis.Redis, session: AsyncSession) -> int:
    """Rewrite every membership key from Postgres, then mark the mirror ready. Returns users written."""
    users = (await session.execute(select(User))).scalars().all()
    groups = (await session.execute(select(Group).where(Group.deleted_at.is_(None)))).scalars().all()
    stored = {g.group_id: g.rules for g in (await session.execute(select(GroupSharingRules))).scalars()}
    stale = [k async for k in r.scan_iter(match="kc:group:*:members")]
    async with r.pipeline(transaction=True) as p:
        if stale:
            p.delete(*stale)
        for u in users:
            fields = _user_fields(u)
            p.hset(keys.user(user_id=u.id), mapping=fields)
            if fields["group_id"]:
                p.sadd(keys.group_members(group_id=fields["group_id"]), u.id)
        for g in groups:
            p.set(keys.group_rules(group_id=g.id), json.dumps(stored.get(g.id, sharing_rules.DEFAULTS), sort_keys=True))
        p.incr(keys.mirror_version())
        p.set(keys.mirror_ready(), str(int(time.time() * 1000)))
        await p.execute()
    return len(users)
