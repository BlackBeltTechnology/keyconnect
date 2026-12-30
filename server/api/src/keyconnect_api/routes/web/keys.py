"""Browser class: API access page data and personal API keys (identity). WP-sync.

Key writes hold the identity sync lock (no reconcile pass sees a half-made change) and are followed by a
reconcile pass (litellm-admin: reconcile right after each change). A LiteLLM failure answers 503 and
leaves the key as it was. The 10 creations per hour limit is web-security's (WP-websec).

Key names are unique per user among listed keys (case-insensitive): a second create with a name in use answers
409 `keyconnect_conflict` before anything is issued. This also makes a double submit of the new-key form create
one key (the second request waits for the lock, then finds the name); across replicas the partial unique index
`uq_api_keys_user_name` is the backstop (the loser's LiteLLM key is deleted again). Revoking deletes the key: it
leaves the list and LiteLLM; the row stays `revoked` (audit trail, reconcile, KPI history) and frees the name.
"""

import logging
import uuid
from datetime import datetime
from typing import Literal

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ... import audit
from ... import settings as settings_mod
from ...auth import WebUser, web_csrf
from ...catalog.conformance_families import chat_families_async
from ...db.models import ApiKey, Group
from ...errors import Code, KeyConnectError
from ...identity import service
from ...litellm_admin import keys as api_keys
from ...litellm_admin.client import LiteLLMError
from ...litellm_admin.teams import ensure_team
from ..common import StrictBody
from ..models_v1 import reachable

router = APIRouter()
log = logging.getLogger("keyconnect.identity")
MODELS = "All models of your group"


class Access(BaseModel):
    base_url: str  # https://<domain>/v1
    key_prefix: str  # sk-kc- (or LiteLLM's sk- when custom values are refused)
    chat_completions_families: list[str]  # families listed for the chat completions fallback
    has_models: bool  # the caller's /v1/models lists at least one


class KeyOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str  # leading part of the secret followed by an ellipsis in the UI
    status: Literal["active", "suspended", "revoked"]
    models: str  # "All models of your group"
    created_at: str
    last_used_at: str | None


class KeyCreate(StrictBody):
    name: str = Field(min_length=1, max_length=64)


class KeyCreated(KeyOut):
    secret: str  # shown exactly once


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _out(k: ApiKey) -> dict:
    return {
        "id": k.id,
        "name": k.name,
        "prefix": k.prefix,
        "status": k.status,
        "models": MODELS,
        "created_at": _iso(k.created_at),
        "last_used_at": _iso(k.last_used_at),
    }


def _taken(name: str) -> KeyConnectError:
    return KeyConnectError(409, Code.CONFLICT, f"You already have a key named {name}")


async def _name_taken(s: AsyncSession, user_id: str, name: str) -> bool:
    q = select(ApiKey.id).where(
        ApiKey.user_id == user_id, ApiKey.status != "revoked", func.lower(ApiKey.name) == name.lower()
    )
    return (await s.execute(q.limit(1))).first() is not None


def _unavailable() -> KeyConnectError:
    return KeyConnectError(503, Code.UNAVAILABLE, "The gateway is not reachable right now. Try again in a minute.")


async def _reconcile() -> None:
    try:
        await service.get().reconcile()
    except Exception:  # the 5-minute pass retries
        log.exception("reconcile after key change failed")


@router.get("/api/web/access")
async def access(who: WebUser) -> Access:
    # Spike 2.12: the pinned LiteLLM accepts custom key values, so keys are always issued as sk-kc-.
    return Access(
        base_url=settings_mod.load().origin + "/v1",
        key_prefix=api_keys.PREFIX,
        chat_completions_families=sorted(await chat_families_async()),
        has_models=bool(who.group_id and await reachable(who.user_id, who.group_id)),
    )


@router.get("/api/web/keys")
async def list_keys(who: WebUser) -> list[KeyOut]:
    async with service.get().sessions() as s:
        q = (
            select(ApiKey)
            .where(ApiKey.user_id == who.user_id, ApiKey.status != "revoked")  # revoked = deleted
            .order_by(ApiKey.created_at.desc())
        )
        return [KeyOut(**_out(k)) for k in (await s.execute(q)).scalars()]


async def issue_key(*, user_id: str, group_id: str, name: str, source: str) -> tuple[str, KeyCreated]:
    """Creates one API key for `user_id` in `group_id` (the API access page's path, also device sign-in): audited
    `key.create` with `source`; 403 `keyconnect_group_required` for a gone group, 409 for a name in use, 503 when
    LiteLLM is down. Returns the secret (shown once) and the key."""
    sync = service.get()
    try:
        async with sync.lock, sync.sessions() as s:
            group = await s.get(Group, group_id)
            if group is None or group.deleted_at is not None:
                raise KeyConnectError(403, Code.GROUP_REQUIRED, "Your account needs exactly one group")
            if await _name_taken(s, user_id, name):
                raise _taken(name)
            team_id = await ensure_team(s, sync.ll, group)
            row, secret = await api_keys.create(
                s, sync.ll, user_id=user_id, group_id=group_id, team_id=team_id, name=name
            )
            audit.record(
                s,
                actor=user_id,
                action="key.create",
                source=source,
                object_type="key",
                object_id=str(row.id),
                group_id=group_id,
            )
            issued = row.token_hash
            try:
                await s.commit()
            except IntegrityError:  # another replica won the name race: undo the issued key
                await s.rollback()
                sync.purge(issued)
                raise _taken(name) from None
            out = KeyCreated(**_out(row), secret=secret)
    except (LiteLLMError, httpx.HTTPError) as e:
        log.warning("key create failed: %s", e)
        raise _unavailable() from e
    await _reconcile()
    return secret, out


@router.post("/api/web/keys", status_code=201, dependencies=[Depends(web_csrf)])
async def create_key(body: KeyCreate, who: WebUser) -> KeyCreated:
    """403 `keyconnect_group_required` without exactly one group; 409 `keyconnect_conflict` for a name in use;
    429 over 10 creations per hour."""
    _, out = await issue_key(user_id=who.user_id, group_id=who.require_group(), name=body.name, source="web")
    return out


@router.delete("/api/web/keys/{key_id}", status_code=204, dependencies=[Depends(web_csrf)])
async def revoke_key(key_id: uuid.UUID, who: WebUser) -> None:
    """Revoke = delete. Blocks the LiteLLM key and busts every replica's /key/info cache, then answers (the key
    is refused everywhere and no longer listed); the LiteLLM `/key/delete` runs in the background (slow with a
    large spend table; leftovers are deleted by reconcile `pending_delete`)."""
    sync = service.get()
    try:
        async with sync.lock, sync.sessions() as s:
            key = await s.get(ApiKey, key_id)
            if key is None or key.user_id != who.user_id:
                raise KeyConnectError(404, Code.NOT_FOUND, "No such key")
            if key.status == "revoked":
                return
            await api_keys.revoke(s, sync.ll, sync.redis, key)
            audit.record(
                s,
                actor=who.user_id,
                action="key.revoke",
                source="web",
                object_type="key",
                object_id=str(key.id),
                group_id=key.group_id,
            )
            await s.commit()
            sync.purge(key.token_hash)
    except (LiteLLMError, httpx.HTTPError) as e:
        log.warning("key revoke failed: %s", e)
        raise _unavailable() from e
    await _reconcile()
