"""LiteLLM management API client (master key, internal network). Every write is logged (`litellm_write_log`).

Only LiteLLM's public management endpoints are used, never its database (spike 2.12: a direct DB write
stays cached for 60 s per replica). The write log records which fields KeyConnect wrote, as hashes
(never secrets), so reconcile can tell KeyConnect's writes from an admin's edits.
"""

import hashlib
import json
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import LitellmWriteLog
from ..security import logscrub


class LiteLLMError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"LiteLLM {status}: {message}")
        self.status = status


def value_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def key_hash(secret: str) -> str:
    """LiteLLM's hashed token for a virtual key (sha256 hex)."""
    return hashlib.sha256(secret.encode()).hexdigest()


SECRET_FIELDS = frozenset({"key", "api_key", "token"})
DELETE_TIMEOUT_S = 600.0


class LiteLLM:
    def __init__(self, base_url: str, master_key: str, http: httpx.AsyncClient | None = None):
        self._http = http or httpx.AsyncClient(timeout=30)
        self._base = base_url.rstrip("/")
        self._auth = {"Authorization": f"Bearer {master_key}"}

    async def aclose(self) -> None:
        await self._http.aclose()

    async def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        try:
            r = await self._http.request(
                method,
                self._base + path,
                json=body,
                params=params,
                headers=self._auth,
                timeout=httpx.USE_CLIENT_DEFAULT if timeout is None else timeout,
            )
        except httpx.TransportError as e:  # down or too slow: the callers' own "try again", never a raw 500
            raise LiteLLMError(503, type(e).__name__) from e
        if r.status_code >= 400:
            # scrubbed: LiteLLM validation/DB errors may echo the request (provider tokens) into logs and the DB
            raise LiteLLMError(r.status_code, logscrub.scrub(r.text[:4000])[:500])
        return r.json() if r.content else None

    async def write(
        self,
        session: AsyncSession,
        object_type: str,
        object_id: str,
        op: str,
        path: str,
        body: dict[str, Any],
        method: str = "POST",
        timeout: float | None = None,
    ) -> Any:
        """A logged write: one `litellm_write_log` row, ok or not; errors re-raised."""
        fields = {k: value_hash(v) for k, v in body.items() if k not in SECRET_FIELDS}
        info = body.get("model_info")
        if isinstance(info, dict):  # per `kc_*` field: reconcile tells KeyConnect's own pause from an admin's
            fields.update({f"model_info.{k}": value_hash(v) for k, v in info.items() if k.startswith("kc_")})
        try:
            result = await self.call(method, path, body, timeout=timeout)
        except (LiteLLMError, httpx.HTTPError) as e:
            session.add(
                LitellmWriteLog(
                    object_type=object_type, object_id=object_id, op=op, fields=fields, ok=False, error=str(e)[:500]
                )
            )
            raise
        session.add(LitellmWriteLog(object_type=object_type, object_id=object_id, op=op, fields=fields, ok=True))
        return result

    # ---- reads
    async def key_info(self, khash: str) -> dict[str, Any] | None:
        try:
            info = await self.call("GET", "/key/info", params={"key": khash})
        except LiteLLMError as e:
            if e.status in (400, 404):
                return None
            raise
        return info.get("info") if isinstance(info, dict) else None

    async def list_keys(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = 1
        while True:
            r = await self.call("GET", "/key/list", params={"return_full_object": "true", "page": page, "size": 100})
            out.extend(r.get("keys", []))
            if page >= int(r.get("total_pages") or 1):
                return out
            page += 1

    async def list_teams(self) -> list[dict[str, Any]]:
        r = await self.call("GET", "/team/list")
        return list(r if isinstance(r, list) else r.get("teams", []))

    async def list_models(self) -> list[dict[str, Any]]:
        """Every deployment once (`/v2/model/info`, paged; `/model/info` lists each model a wildcard serves):
        {model_name, litellm_params, model_info{id, db_model, kc_*...}}."""
        out: list[dict[str, Any]] = []
        page = 1
        while True:
            r = await self.call("GET", "/v2/model/info", params={"page": page, "size": 100})
            out.extend(r.get("data", []))
            if page >= int(r.get("total_pages") or 1):
                return out
            page += 1

    async def list_users(self) -> list[dict[str, Any]]:
        r = await self.call("GET", "/user/list", params={"page": 1, "page_size": 100})
        return list(r.get("users", []) if isinstance(r, dict) else r)

    # ---- keys
    async def generate_key(self, session: AsyncSession, key_id: str, body: dict[str, Any]) -> Any:
        return await self.write(session, "key", key_id, "new", "/key/generate", body)

    async def update_key(self, session: AsyncSession, khash: str, body: dict[str, Any]) -> Any:
        return await self.write(session, "key", khash, "update", "/key/update", {"key": khash, **body})

    async def block_key(self, session: AsyncSession, khash: str) -> Any:
        return await self.write(session, "key", khash, "block", "/key/block", {"key": khash})

    async def unblock_key(self, session: AsyncSession, khash: str) -> Any:
        return await self.write(session, "key", khash, "unblock", "/key/unblock", {"key": khash})

    async def delete_key(self, session: AsyncSession, khash: str) -> Any:
        """Slow with a large spend table (> 60 s at ~300k rows): run in the background, long timeout."""
        body = {"keys": [khash]}
        return await self.write(session, "key", khash, "delete", "/key/delete", body, timeout=DELETE_TIMEOUT_S)

    # ---- teams
    async def new_team(self, session: AsyncSession, group_id: str, body: dict[str, Any]) -> Any:
        return await self.write(session, "team", group_id, "new", "/team/new", body)

    async def update_team(self, session: AsyncSession, team_id: str, body: dict[str, Any]) -> Any:
        return await self.write(session, "team", team_id, "update", "/team/update", {"team_id": team_id, **body})

    async def delete_team(self, session: AsyncSession, team_id: str) -> Any:
        return await self.write(session, "team", team_id, "delete", "/team/delete", {"team_ids": [team_id]})

    # ---- admin users (seats)
    async def new_user(self, session: AsyncSession, user_id: str, body: dict[str, Any]) -> Any:
        return await self.write(session, "user", user_id, "new", "/user/new", {"user_id": user_id, **body})

    async def delete_user(self, session: AsyncSession, user_id: str) -> Any:
        return await self.write(session, "user", user_id, "delete", "/user/delete", {"user_ids": [user_id]})
