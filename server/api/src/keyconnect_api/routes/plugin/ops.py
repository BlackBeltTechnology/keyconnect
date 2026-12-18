"""Plugin Operations and access pages (admin-plugin "Requests page", "Keys page", "Models page", "Health page",
"Audit log viewer"; tasks 6.9, 8.4). Reads only, except key revoke and short names (audited, source "LiteLLM plugin").
"""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from fastapi import APIRouter
from keyconnect_plugin.events import AppEventType
from keyconnect_plugin.ledger import keys as ledger_keys
from sqlalchemy import String, cast, func, or_, select

from ... import audit
from ...catalog import served
from ...db.models import Account, ApiKey, AuditEvent, CatalogVersion, Group, RequestEventRow, Setting, User
from ...errors import Code, KeyConnectError, unavailable
from ...identity import service as identity_service
from ...identity import tenancy
from ...litellm_admin import keys as api_keys
from ...litellm_admin.client import LiteLLMError
from ...plugin import auth as pauth
from ...plugin import health
from ...security import runtime
from ..common import StrictBody
from .groups import SOURCE

router = APIRouter()
log = logging.getLogger("keyconnect.plugin")
REFUSED = ("keyconnect_no_room", "gateway_refusal")
FAMILY = {"anthropic": "Claude", "openai": "OpenAI", "chatgpt": "ChatGPT", "gemini": "Gemini", "deepseek": "DeepSeek"}
SHORT_NAMES = "plugin.short_names"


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


# ---------------------------------------------------------------- models and short names
async def _short_names(session) -> dict[str, str]:  # type: ignore[no-untyped-def]
    row = await session.get(Setting, SHORT_NAMES, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _served(session) -> dict[str, set[str]]:  # type: ignore[no-untyped-def]
    """Model id -> groups that can use it (a group can use a model when one of its active accounts serves it)."""
    out: dict[str, set[str]] = {}
    q = select(Account.models, Account.group_id).where(
        Account.status.in_(("active", "refresh_failing")), ~Account.admin_disabled
    )
    for models, gid in (await session.execute(q)).all():
        for m in models or []:
            out.setdefault(m, set()).add(gid or "*")
    return out


@router.get("/models")
async def models_page(who: pauth.Admin) -> dict:
    async with runtime.get().db() as session:
        served_by = await _served(session)
        gnames = dict((await session.execute(select(Group.id, Group.name).where(Group.deleted_at.is_(None)))).all())
        short = await _short_names(session)
        cat = (
            await session.execute(
                select(CatalogVersion.source, CatalogVersion.fetched_at)
                .where(CatalogVersion.accepted.is_(True))
                .order_by(CatalogVersion.fetched_at.desc())
                .limit(1)
            )
        ).first()
    rows = []
    for mid in sorted(served_by):
        entry = served.lookup(mid) or {}
        gids = served_by[mid]
        groups = (
            [{"id": "*", "name": "All groups"}]
            if "*" in gids
            else [{"id": g, "name": gnames[g]} for g in sorted(gids, key=lambda g: gnames.get(g, "")) if g in gnames]
        )
        rows.append({"id": mid, "context": entry.get("max_input_tokens") or entry.get("max_tokens"), "groups": groups})
    return {
        "models": rows,
        "short_names": [{"name": k, "target": v} for k, v in sorted(short.items())],
        "source": {"name": cat[0], "updated_at": cat[1].isoformat()} if cat else None,
    }


class ShortName(StrictBody):
    target: str


async def _mirror_short(names: dict[str, str]) -> None:
    await identity_service.get().redis.set(ledger_keys.cfg_short_names(), json.dumps(names, sort_keys=True))


@router.put("/short-names/{name}")
async def set_short_name(name: str, body: ShortName, who: pauth.Writer) -> dict:
    """Scenarios "Short name added", "Short name across providers refused"."""
    name, target = name.strip(), body.target.strip()
    if not name or "/" in name or len(name) > 64:
        raise _bad("A short name is one word without a slash.")
    async with runtime.get().db() as session:
        names = await _short_names(session)
        old = names.get(name)
        if old and old.split("/", 1)[0] != target.split("/", 1)[0]:
            raise _bad("A short name can't switch provider.")
        if target not in await _served(session) and served.lookup(target) is None:
            raise _bad(f"No account serves {target}.")
        names[name] = target
        row = await session.get(Setting, SHORT_NAMES)
        if row is None:
            session.add(Setting(key=SHORT_NAMES, value=names))
        else:
            row.value = dict(names)
        audit.record(
            session,
            actor=who.user_id,
            action="short_name.set",
            source=SOURCE,
            object_type="short_name",
            object_id=name,
            before={"target": old} if old else None,
            after={"target": target},
        )
        await session.commit()
    await _mirror_short(names)
    return {"name": name, "target": target}


@router.delete("/short-names/{name}")
async def delete_short_name(name: str, who: pauth.Writer) -> dict:
    async with runtime.get().db() as session:
        names = await _short_names(session)
        old = names.pop(name, None)
        row = await session.get(Setting, SHORT_NAMES)
        if old is None or row is None:
            raise KeyConnectError(404, Code.NOT_FOUND, "Short name not found")
        row.value = dict(names)
        audit.record(
            session,
            actor=who.user_id,
            action="short_name.remove",
            source=SOURCE,
            object_type="short_name",
            object_id=name,
            before={"target": old},
        )
        await session.commit()
    await _mirror_short(names)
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
