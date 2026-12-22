"""Writes the audit journal and the live feed, in the caller's transaction."""

import json
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def log(
    connection: AsyncConnection,
    case_id: UUID | None,
    action: str,
    target_kind: str,
    target_id: UUID,
    detail: dict[str, JsonValue] | None = None,
) -> None:
    """Record who did what. The detail holds IDs and states, never message text."""
    await connection.execute(
        text("SELECT audit.log(:case_id, :action, :kind, :target, CAST(:detail AS jsonb))"),
        {
            "case_id": case_id,
            "action": action,
            "kind": target_kind,
            "target": str(target_id),
            "detail": json.dumps(detail or {}),
        },
    )


async def emit(
    connection: AsyncConnection, case_id: UUID, event_type: str, payload: dict[str, JsonValue]
) -> None:
    """Add one live update. The payload must match the live_update contract."""
    await connection.execute(
        text("SELECT audit.emit(:case_id, :type, CAST(:payload AS jsonb))"),
        {"case_id": case_id, "type": event_type, "payload": json.dumps(payload)},
    )
