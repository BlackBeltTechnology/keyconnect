"""Browser class: API access page data and personal API keys (identity). WP-sync."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ...auth import WebUser, web_csrf
from ...errors import not_implemented
from ..common import StrictBody

router = APIRouter()


class Access(BaseModel):
    base_url: str  # https://<domain>/v1
    key_prefix: str  # sk-kc- (or LiteLLM's sk- when custom values are refused)
    chat_completions_families: list[str]  # families listed for the chat completions fallback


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


@router.get("/api/web/access")
def access(who: WebUser) -> Access:
    raise not_implemented()


@router.get("/api/web/keys")
def list_keys(who: WebUser) -> list[KeyOut]:
    raise not_implemented()


@router.post("/api/web/keys", status_code=201, dependencies=[Depends(web_csrf)])
def create_key(body: KeyCreate, who: WebUser) -> KeyCreated:
    """403 `keyconnect_group_required` without exactly one group; 429 over 10 creations per hour."""
    raise not_implemented()


@router.delete("/api/web/keys/{key_id}", status_code=204, dependencies=[Depends(web_csrf)])
def revoke_key(key_id: uuid.UUID, who: WebUser) -> None:
    """Deletes the LiteLLM key, busts every replica's /key/info cache; the key stays listed as Revoked."""
    raise not_implemented()
