"""Reconcile of KeyConnect-owned LiteLLM keys and teams (litellm-admin; every 5 minutes and after changes).

Desired state comes from Postgres: a key's team (its group's team), blocked iff `suspended`, limits
rpm 120 / parallel 8. Drift is put back and audited with the actor attributed from the admin gate access
log (an admin request on `gateway.<domain>` within 2 minutes of the edit, else "unknown admin (LiteLLM
admin site)"). A KeyConnect key missing in LiteLLM was deleted by an admin: it is marked Revoked, never
recreated. A Revoked key still in LiteLLM (background delete unfinished) is blocked again if needed and
reported in `pending_delete`. Keys and teams created outside KeyConnect are blocked, audited and alerted.
Deployments (accounts) are reconciled in `deployments.py`.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import ApiKey, GateAccessLog, Group, OperatorAlert
from .client import LiteLLM
from .keys import MAX_PARALLEL, RPM_LIMIT, bust

UNKNOWN_ADMIN = "unknown admin (LiteLLM admin site)"
ATTRIBUTION_WINDOW = timedelta(minutes=2)
UI_TEAM = "litellm-dashboard"  # LiteLLM's own admin-UI session keys
log = logging.getLogger("keyconnect.litellm_admin")


@dataclass
class Report:
    restored: list[str] = field(default_factory=list)
    revoked: list[str] = field(default_factory=list)
    foreign_keys: list[str] = field(default_factory=list)
    foreign_teams: list[str] = field(default_factory=list)
    pending_delete: list[str] = field(default_factory=list)  # revoked, still in LiteLLM: caller deletes


def _when(obj: dict[str, Any]) -> datetime | None:
    raw = obj.get("updated_at") or obj.get("created_at")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


async def attribute(session: AsyncSession, at: datetime | None) -> str:
    """The one admin seen on the gateway host within 2 minutes of `at`; none or several -> UNKNOWN_ADMIN."""
    if at is None:
        return UNKNOWN_ADMIN
    q = select(GateAccessLog).where(
        GateAccessLog.host.like("gateway.%"),
        GateAccessLog.at >= at - ATTRIBUTION_WINDOW,
        GateAccessLog.at <= at + ATTRIBUTION_WINDOW,
    )
    admins = {r.user_id for r in (await session.execute(q)).scalars()}
    return admins.pop() if len(admins) == 1 else UNKNOWN_ADMIN  # several admins in the window: unknown (E3017)


async def _alert(session: AsyncSession, incident: str, detail: dict[str, Any]) -> None:
    q = select(OperatorAlert).where(OperatorAlert.incident == incident, OperatorAlert.resolved_at.is_(None))
    if (await session.execute(q)).scalar_one_or_none() is None:
        session.add(OperatorAlert(incident=incident, detail=detail))


async def _blocked_drift(session: AsyncSession, ll: LiteLLM, row: ApiKey) -> bool | None:
    """The `blocked` value to restore, re-checked right before acting: a suspend/revoke on another replica writes
    LiteLLM first and commits the row after, so the list can be newer than the row (doubt review). Fresh key first,
    then the fresh row; None = they agree now (or the key is gone or revoked)."""
    fresh = await ll.key_info(row.token_hash)
    await session.refresh(row)
    if fresh is None or row.status == "revoked":
        return None
    want = row.status == "suspended"
    return want if bool(fresh.get("blocked")) != want else None


async def reconcile(session: AsyncSession, ll: LiteLLM, r: aioredis.Redis | None = None) -> Report:
    """One pass over keys and teams. Caller commits."""
    report = Report()
    # Only a key whose row was committed BEFORE the list fetch can be "deleted in LiteLLM": its key was issued before
    # that commit, so the list has it unless an admin deleted it. A key committed during the fetch (another replica;
    # CI run 45291405304) waits for the next pass. Everything else is judged on rows read AFTER the lists, so a key
    # suspended or moved during the fetch is never put back from a stale row (doubt review).
    listed = set((await session.execute(select(ApiKey.token_hash).where(ApiKey.status != "revoked"))).scalars())
    live: dict[str, dict[str, Any]] = {str(k["token"]): k for k in await ll.list_keys() if k.get("token")}
    teams = {t["team_id"]: t for t in await ll.list_teams() if t.get("team_id")}
    groups = {g.id: g for g in (await session.execute(select(Group))).scalars()}
    ours = list((await session.execute(select(ApiKey).where(ApiKey.status != "revoked"))).scalars())
    for row in ours:
        k = live.get(row.token_hash)
        if k is None and row.token_hash not in listed:
            continue  # committed during the fetch: the next pass decides
        if k is None:
            row.status = "revoked"
            row.revoked_at = datetime.now().astimezone()
            report.revoked.append(str(row.id))
            audit.record(
                session,
                actor=UNKNOWN_ADMIN,
                action="reconcile.key_deleted",
                source="reconcile",
                object_type="key",
                object_id=str(row.id),
                group_id=row.group_id,
            )
            await bust(r, key_hash_=row.token_hash)
            continue
        group = groups.get(row.group_id or "")
        want = {"rpm_limit": RPM_LIMIT, "max_parallel_requests": MAX_PARALLEL}
        if group and group.litellm_team_id:
            want["team_id"] = group.litellm_team_id  # type: ignore[assignment]
        drift = {f: v for f, v in want.items() if k.get(f) != v}
        want_blocked = row.status == "suspended"
        before = {f: k.get(f) for f in drift}
        if drift:
            await ll.update_key(session, row.token_hash, drift)
        if bool(k.get("blocked")) != want_blocked:
            flip = await _blocked_drift(session, ll, row)
            if flip is not None:
                before["blocked"] = not flip
                drift["blocked"] = flip
                await (ll.block_key if flip else ll.unblock_key)(session, row.token_hash)
        if drift:
            report.restored.append(str(row.id))
            audit.record(
                session,
                actor=await attribute(session, _when(k)),
                action="reconcile.restore",
                source="reconcile",
                object_type="key",
                object_id=str(row.id),
                group_id=row.group_id,
                before=before,
                after=drift,
            )
            await bust(r, key_hash_=row.token_hash)
    revoked = set((await session.execute(select(ApiKey.token_hash).where(ApiKey.status == "revoked"))).scalars())
    for token in sorted(revoked & live.keys()):  # background delete not finished (restart, LiteLLM down)
        if not live[token].get("blocked"):
            await ll.block_key(session, token)
            await bust(r, key_hash_=token)
        report.pending_delete.append(token)
    known = {row.token_hash for row in ours} | revoked
    for token, k in live.items():
        if token in known or k.get("blocked") or k.get("team_id") == UI_TEAM:
            continue
        if (k.get("metadata") or {}).get("kc_key_id"):
            continue  # KeyConnect key whose row is not visible here (e.g. created after the read)
        await ll.block_key(session, token)
        report.foreign_keys.append(token)
        audit.record(
            session,
            actor=await attribute(session, _when(k)),
            action="reconcile.foreign_key_blocked",
            source="reconcile",
            object_type="key",
            object_id=k.get("key_alias") or token[:12],
        )
    owned_teams = {g.litellm_team_id for g in groups.values() if g.litellm_team_id}
    for tid, t in teams.items():
        if tid in owned_teams or tid == UI_TEAM or t.get("blocked") or (t.get("metadata") or {}).get("kc_group_id"):
            continue
        await ll.write(session, "team", tid, "block", "/team/block", {"team_id": tid})
        report.foreign_teams.append(tid)
        audit.record(
            session,
            actor=await attribute(session, _when(t)),
            action="reconcile.foreign_team_blocked",
            source="reconcile",
            object_type="team",
            object_id=tid,
        )
    if report.foreign_keys or report.foreign_teams:
        log.warning(
            "reconcile blocked foreign LiteLLM objects: keys=%d teams=%d",
            len(report.foreign_keys),
            len(report.foreign_teams),
        )
        await _alert(
            session, "litellm_foreign_objects", {"keys": len(report.foreign_keys), "teams": report.foreign_teams}
        )
    return report
