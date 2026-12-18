"""Plugin Operations and access pages (admin-plugin "Requests page", "Keys page", "Health page", "Audit log viewer";
tasks 6.9, 8.4). Reads only, except key revoke (audited, source "LiteLLM plugin"). Models: `models.py`.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from fastapi import APIRouter
from keyconnect_plugin.events import AppEventType
from sqlalchemy import String, cast, func, or_, select

from ... import audit
from ...db.models import Account, ApiKey, AuditEvent, Group, RequestEventRow, User
from ...errors import Code, KeyConnectError, unavailable
from ...identity import service as identity_service
from ...identity import tenancy
from ...litellm_admin import keys as api_keys
from ...litellm_admin.client import LiteLLMError
from ...plugin import auth as pauth
from ...plugin import health
from ...security import runtime
from .groups import SOURCE

router = APIRouter()
log = logging.getLogger("keyconnect.plugin")
REFUSED = ("keyconnect_no_room", "gateway_refusal")
FAMILY = {"anthropic": "Claude", "openai": "OpenAI", "chatgpt": "ChatGPT", "gemini": "Gemini", "deepseek": "DeepSeek"}


async def _now() -> datetime:
    return datetime.fromtimestamp(await runtime.get().now(), UTC)


def _bad(message: str) -> KeyConnectError:
    return KeyConnectError(400, Code.BAD_REQUEST, message)


# ---------------------------------------------------------------- requests (last 7 days, moved or refused)
def _what(e: RequestEventRow) -> str:
    if e.status_class == "keyconnect_no_room":
        fam = FAMILY.get(e.provider_family or "", "")
        return f"Refused: every {fam + ' ' if fam else ''}account at its limit for others"
    if e.status_class in REFUSED:
        return f"Refused: {(e.error_type or 'refused by KeyConnect').removeprefix('keyconnect_').replace('_', ' ')}"
    return "Moved to another account, thinking kept"


@router.get("/requests")
async def requests_page(who: pauth.Admin, q: str = "", kind: Literal["", "moved", "refused"] = "") -> dict:
    since = await _now() - timedelta(days=7)
    moved = RequestEventRow.failover.is_(True)
    refused = RequestEventRow.status_class.in_(REFUSED)
    async with runtime.get().db() as session:
        base = select(RequestEventRow).where(RequestEventRow.ts >= since, or_(moved, refused))
        counts = {
            "moved": await session.scalar(
                select(func.count()).select_from(RequestEventRow).where(RequestEventRow.ts >= since, moved)
            )
            or 0,
            "refused": await session.scalar(
                select(func.count()).select_from(RequestEventRow).where(RequestEventRow.ts >= since, refused)
            )
            or 0,
            "lost": 0,  # KeyConnect never drops a message silently (main goal); kept visible on purpose
        }
        if kind:
            base = base.where(moved if kind == "moved" else refused)
        if q.strip():
            like = f"%{q.strip().lower()}%"
            who_like = or_(func.lower(User.display_name).like(like), func.lower(User.email).like(like))
            users = select(User.id).where(who_like)
            groups = select(Group.id).where(func.lower(Group.name).like(like))
            base = base.where(or_(RequestEventRow.user_id.in_(users), RequestEventRow.group_id.in_(groups)))
        events = list((await session.execute(base.order_by(RequestEventRow.ts.desc()).limit(200))).scalars())
        uids = {e.user_id for e in events}
        names = dict((await session.execute(select(User.id, User.display_name).where(User.id.in_(uids)))).all())
        gnames = dict((await session.execute(select(Group.id, Group.name))).all())
        aids = {e.account_id for e in events if e.account_id}
        labels = dict((await session.execute(select(Account.id, Account.label).where(Account.id.in_(aids)))).all())
    return {
        "counts": counts,
        "rows": [
            {
                "id": e.request_id,
                "when": e.ts.isoformat(),
                "user": {"user_id": e.user_id, "name": names.get(e.user_id, e.user_id)},
                "group": {"id": e.group_id, "name": gnames.get(e.group_id, "")},
                "model": e.model,
                "kind": "refused" if e.status_class in REFUSED else "moved",
                "what": _what(e),
                "account": labels.get(e.account_id) if e.account_id else None,
                "http_status": e.http_status,
            }
            for e in events
        ],
    }


# ---------------------------------------------------------------- keys
@router.get("/keys")
async def list_keys(who: pauth.Admin) -> list[dict]:
    async with runtime.get().db() as session:
        rows = (
            await session.execute(
                select(ApiKey, User.display_name, Group.name)
                .join(User, User.id == ApiKey.user_id)
                .outerjoin(Group, Group.id == ApiKey.group_id)
                .where(ApiKey.status != "revoked")
                .order_by(User.display_name, ApiKey.name)
            )
        ).all()
    return [
        {
            "id": str(k.id),
            "name": k.name,
            "prefix": k.prefix,
            "status": k.status,
            "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None,
            "owner": {"user_id": k.user_id, "name": owner},
            "group": {"id": k.group_id, "name": gname or ""} if k.group_id else None,
            "created_at": k.created_at.isoformat() if k.created_at else None,
        }
        for k, owner, gname in rows
    ]


@router.post("/keys/{key_id}/revoke")
async def revoke_key(key_id: uuid.UUID, who: pauth.Writer) -> dict:
    """Scenario "Leaked key": the same path as a user's own revoke (block, cache bust on every replica, background
    delete), the owner notified, audited."""
    sync = identity_service.get()
    try:
        async with sync.lock, sync.sessions() as s:
            key = await s.get(ApiKey, key_id)
            if key is None:
                raise KeyConnectError(404, Code.NOT_FOUND, "No such key")
            if key.status == "revoked":
                return {"ok": True}
            await api_keys.revoke(s, sync.ll, sync.redis, key)
            audit.record(
                s,
                actor=who.user_id,
                action="key.revoke",
                source=SOURCE,
                object_type="key",
                object_id=str(key.id),
                group_id=key.group_id,
                after={"name": key.name, "owner": key.user_id},
            )
            text = f'An admin revoked your API key "{key.name}".'
            await tenancy.notify(s, key.user_id, AppEventType.KEY_REVOKED, {"key_ids": [str(key.id)], "text": text})
            await s.commit()
            sync.purge(key.token_hash)
    except (LiteLLMError, httpx.HTTPError) as e:
        log.warning("admin key revoke failed: %s", e)
        raise unavailable("LiteLLM did not take the change. Try again.") from None
    return {"ok": True}


# ---------------------------------------------------------------- health
@router.get("/health")
async def health_page(who: pauth.Admin) -> dict:
    """The last background result (no probe per request)."""
    return {"checks": health.ordered(await health.stored(runtime.get()))}


# ---------------------------------------------------------------- audit log
def _outcome(e: AuditEvent) -> str:
    refused = e.action.endswith(".refused") or e.action == "gate.refused" or (e.after or {}).get("outcome") == "refused"
    return "refused" if refused else "done"


@router.get("/audit")
async def audit_page(
    who: pauth.Admin,
    group: str = "",
    source: str = "",
    outcome: Literal["", "done", "refused"] = "",
    q: str = "",
    since: str = "",
    limit: int = 200,
) -> dict:
    """Newest first, OWASP attributes: when, who (and surface), action and object, outcome, old and new value."""
    stmt = select(AuditEvent, User.display_name).outerjoin(User, User.id == AuditEvent.actor)
    if group:
        stmt = stmt.where(AuditEvent.group_id == group)
    if source:
        stmt = stmt.where(AuditEvent.source == source)
    if since:
        try:
            stmt = stmt.where(AuditEvent.at >= datetime.fromisoformat(since))
        except ValueError:
            raise _bad("since is an ISO 8601 time") from None
    if outcome:
        refused = or_(AuditEvent.action.like("%.refused"), cast(AuditEvent.after["outcome"], String) == '"refused"')
        stmt = stmt.where(refused if outcome == "refused" else ~refused)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(User.display_name).like(like),
                func.lower(AuditEvent.action).like(like),
                func.lower(AuditEvent.object_id).like(like),
            )
        )
    async with runtime.get().db() as session:
        rows = (await session.execute(stmt.order_by(AuditEvent.id.desc()).limit(max(1, min(limit, 500))))).all()
        gnames = dict((await session.execute(select(Group.id, Group.name))).all())
    out: list[dict[str, Any]] = []
    for e, name in rows:
        out.append(
            {
                "id": e.id,
                "when": e.at.isoformat() if e.at else None,
                "who": name or e.actor,
                "actor": e.actor,
                "source": e.source,
                "action": e.action,
                "object": {"type": e.object_type, "id": e.object_id},
                "group": {"id": e.group_id, "name": gnames.get(e.group_id, "")} if e.group_id else None,
                "outcome": _outcome(e),
                "before": e.before,
                "after": e.after,
            }
        )
    return {"rows": out}
