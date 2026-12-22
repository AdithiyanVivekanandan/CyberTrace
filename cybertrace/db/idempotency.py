"""Runs a command once per user, command and idempotency key."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Self
from uuid import UUID

from pydantic import BaseModel, JsonValue
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.errors import AppError

RESERVE = text(
    "INSERT INTO control.idempotency_keys (user_id, command, key, request_sha256)"
    " VALUES (:user_id, :command, :key, :request_sha256) ON CONFLICT DO NOTHING RETURNING key"
)
FIND = text(
    "SELECT request_sha256, response_status, response_body FROM control.idempotency_keys"
    " WHERE user_id = :user_id AND command = :command AND key = :key"
)
FINISH = text(
    "UPDATE control.idempotency_keys"
    " SET response_status = :status, response_body = CAST(:body AS jsonb)"
    " WHERE user_id = :user_id AND command = :command AND key = :key"
)


@dataclass(frozen=True)
class RequestKey:
    key: str
    request_sha256: bytes


@dataclass(frozen=True)
class Reply:
    status: int
    body: JsonValue

    @classmethod
    def of(cls, status: int, model: BaseModel) -> Self:
        return cls(status, model.model_dump(mode="json"))


async def run_once(
    connection: AsyncConnection,
    user_id: UUID,
    command: str,
    request: RequestKey,
    work: Callable[[], Awaitable[Reply]],
) -> Reply:
    """Run the work and store its reply, or return the reply stored by an earlier identical request.

    The key is stored in the same transaction as the work. An identical request that arrives
    meanwhile waits for that transaction. If the work fails, the key is gone too and may be retried.
    """
    row = {"user_id": user_id, "command": command, "key": request.key}
    reserved = await connection.execute(RESERVE, row | {"request_sha256": request.request_sha256})
    if reserved.first():
        reply = await work()
        await connection.execute(
            FINISH, row | {"status": reply.status, "body": json.dumps(reply.body)}
        )
        return reply
    stored = (await connection.execute(FIND, row)).one()
    if stored.request_sha256 != request.request_sha256:
        raise AppError("IDEMPOTENCY_MISMATCH", "This key was used for a different request.")
    return Reply(stored.response_status, stored.response_body)
