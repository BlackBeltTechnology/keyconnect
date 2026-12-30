"""Member API keys = LiteLLM team keys bound to one user (identity; spike 2.12).

Values are `sk-kc-<random>` issued by KeyConnect through `/key/generate {"key": ...}`; LiteLLM silently
keeps an existing key on a value collision, so a new value is checked with `/key/info` first and the
stored team is verified after. Only the hash and a display prefix are kept. Suspension is
`/key/block`/`/key/unblock`, a group move `/key/update {"team_id"}`; each is followed by a `kc:chan:keycache`
publish so every keyconnect-api replica drops its 15 s `/key/info` cache. Revocation is `/key/block` first (fast,
reaches every LiteLLM replica at once, spike 2.12; the key is Revoked only after it succeeded), then `/key/delete`
in the background (`delete_revoked`, retried by the caller): with a large spend table LiteLLM's delete can take
over 60 s.
"""

import secrets
import uuid
from datetime import UTC, datetime

import redis.asyncio as aioredis
from keyconnect_plugin.events import Channel, publish_payload
from keyconnect_plugin.ledger import client as ledger_client
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ApiKey
from .client import LiteLLM, LiteLLMError, key_hash

PREFIX = "sk-kc-"
DISPLAY_PREFIX_LEN = 10
RPM_LIMIT = 120
MAX_PARALLEL = 8


def _now() -> datetime:
    return datetime.now(UTC)


async def bust(r: aioredis.Redis | None, *, key_hash_: str | None = None, user_id: str | None = None) -> None:
    if r is None:
        return
    payload = {"key_hash": key_hash_} if key_hash_ else {"user_id": user_id}
    await ledger_client.publish(r, Channel.KEY_CACHE, publish_payload(**payload))


async def create(
    session: AsyncSession, ll: LiteLLM, *, user_id: str, group_id: str, team_id: str, name: str
) -> tuple[ApiKey, str]:
    """Issue a key; returns (row, secret). The secret is never stored or returned again."""
    key_id = uuid.uuid4()
    for _ in range(3):
        secret = PREFIX + secrets.token_urlsafe(32)
        if await ll.key_info(key_hash(secret)) is None:
            break
    else:  # pragma: no cover - 3 collisions of 256 random bits
        raise LiteLLMError(409, "could not find a free key value")
    h = key_hash(secret)
    await ll.generate_key(
        session,
        str(key_id),
        {
            "key": secret,
            "team_id": team_id,
            "key_alias": f"kc-{key_id}",
            "metadata": {"kc_user": user_id, "kc_key_id": str(key_id), "kc_name": name},
            "rpm_limit": RPM_LIMIT,
            "max_parallel_requests": MAX_PARALLEL,
        },
    )
    info = await ll.key_info(h)
    if info is None or info.get("team_id") != team_id:
        raise LiteLLMError(409, "issued key does not match the request (value collision)")
    row = ApiKey(
        id=key_id,
        user_id=user_id,
        group_id=group_id,
        name=name,
        prefix=secret[:DISPLAY_PREFIX_LEN],
        token_hash=h,
        status="active",
    )
    session.add(row)
    return row, secret


async def _gone_on(e: LiteLLMError, ll: LiteLLM, khash: str) -> bool:
    """A 400/404 for a key LiteLLM no longer has: the key is already deleted (`/key/info` answers nothing, or the
    deleted-key record LiteLLM keeps: `deleted_at` / status `deleted`)."""
    if e.status not in (400, 404):
        return False
    info = await ll.key_info(khash)
    return info is None or bool(info.get("deleted_at")) or info.get("status") == "deleted"


async def revoke(session: AsyncSession, ll: LiteLLM, r: aioredis.Redis | None, key: ApiKey) -> None:
    """Block in LiteLLM, then mark Revoked. A LiteLLM failure leaves the row unchanged (re-raised).
    The caller deletes the key in the background (`delete_revoked`) after its commit."""
    if key.status == "revoked":
        return
    try:
        await ll.block_key(session, key.token_hash)
    except LiteLLMError as e:
        if not await _gone_on(e, ll, key.token_hash):
            raise
    key.status, key.revoked_at = "revoked", _now()
    await bust(r, key_hash_=key.token_hash)


async def delete_revoked(session: AsyncSession, ll: LiteLLM, khash: str) -> None:
    """`/key/delete` of a revoked (already blocked) key; already gone counts as done. Errors re-raised."""
    try:
        await ll.delete_key(session, khash)
    except LiteLLMError as e:
        if not await _gone_on(e, ll, khash):
            raise


async def user_keys(session: AsyncSession, user_id: str, *statuses: str) -> list[ApiKey]:
    q = select(ApiKey).where(ApiKey.user_id == user_id, ApiKey.status.in_(statuses))
    return list((await session.execute(q)).scalars())


async def suspend_user(session: AsyncSession, ll: LiteLLM, r: aioredis.Redis | None, user_id: str) -> int:
    keys = await user_keys(session, user_id, "active")
    for k in keys:
        await ll.block_key(session, k.token_hash)
        k.status, k.suspended_at = "suspended", _now()
        await bust(r, key_hash_=k.token_hash)
    return len(keys)


async def move_user(
    session: AsyncSession, ll: LiteLLM, r: aioredis.Redis | None, user_id: str, group_id: str, team_id: str
) -> int:
    """Move active keys to the new team; suspended keys come back unblocked in that team."""
    moved = 0
    for k in await user_keys(session, user_id, "active", "suspended"):
        if k.group_id != group_id:
            await ll.update_key(session, k.token_hash, {"team_id": team_id})
            k.group_id = group_id
            moved += 1
        if k.status == "suspended":
            await ll.unblock_key(session, k.token_hash)
            k.status, k.suspended_at = "active", None
        await bust(r, key_hash_=k.token_hash)
    return moved


async def revoke_user(session: AsyncSession, ll: LiteLLM, r: aioredis.Redis | None, user_id: str) -> list[str]:
    """Revokes every active or suspended key; returns their hashes for the background delete."""
    keys = await user_keys(session, user_id, "active", "suspended")
    for k in keys:
        await revoke(session, ll, r, k)
    return [k.token_hash for k in keys]
