from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.domains.auth.schemas import Me


@dataclass(frozen=True)
class StoredLogin:
    user_id: UUID
    password_hash: str
    disabled: bool


async def begin_attempt(connection: AsyncConnection, email_sha256: bytes, address: str) -> bool:
    result = await connection.execute(
        text("SELECT control.begin_login_attempt(:email, :address)"),
        {"email": email_sha256, "address": address},
    )
    return bool(result.scalar_one())


async def find_login(connection: AsyncConnection, email: str) -> StoredLogin | None:
    result = await connection.execute(
        text("SELECT user_id, password_hash, disabled FROM control.auth_lookup(:email)"),
        {"email": email},
    )
    row = result.first()
    return StoredLogin(row.user_id, row.password_hash, row.disabled) if row else None


async def create_session(
    connection: AsyncConnection,
    token_sha256: bytes,
    user_id: UUID,
    idle: timedelta,
    lifetime: timedelta,
) -> None:
    await connection.execute(
        text("SELECT control.create_session(:token, :user_id, :idle, :lifetime)"),
        {"token": token_sha256, "user_id": user_id, "idle": idle, "lifetime": lifetime},
    )


async def record_login(connection: AsyncConnection, user_id: UUID, email_sha256: bytes) -> None:
    await connection.execute(
        text("SELECT control.clear_login_attempts(:email)"), {"email": email_sha256}
    )
    await connection.execute(
        text("SELECT audit.log(NULL, 'auth.login', 'user', :user_id)"), {"user_id": str(user_id)}
    )


async def find_session(connection: AsyncConnection, token_sha256: bytes) -> Me | None:
    result = await connection.execute(
        text(
            "SELECT user_id, tenant_id, email, display_name, role"
            " FROM control.resolve_session(:token)"
        ),
        {"token": token_sha256},
    )
    row = result.mappings().first()
    return Me.model_validate(row) if row else None


async def revoke_session(connection: AsyncConnection, token_sha256: bytes) -> None:
    await connection.execute(text("SELECT control.revoke_session(:token)"), {"token": token_sha256})
