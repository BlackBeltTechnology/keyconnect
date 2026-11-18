"""Audit trail (litellm-admin "Admin audit sources"): one append-only `audit_events` row per call.

Frozen signature (docs/architecture.md section 3). Works with a sync `Session` or an `AsyncSession`
(only `add` is used); the row is written when the caller commits, so it shares the change's transaction.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from .db.models import AuditEvent


def record(
    session: Session | AsyncSession,
    *,
    actor: str,
    action: str,
    source: str,
    object_type: str | None = None,
    object_id: str | None = None,
    group_id: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditEvent(
            actor=actor,
            action=action,
            source=source,
            object_type=object_type,
            object_id=object_id,
            group_id=group_id,
            before=before,
            after=after,
        )
    )
