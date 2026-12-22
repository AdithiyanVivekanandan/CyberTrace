import hashlib
import ipaddress
import secrets
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from cybertrace.core.errors import AppError
from cybertrace.core.passwords import password_matches
from cybertrace.db.transactions import case_transaction, service_transaction, user_transaction
from cybertrace.domains.auth import repo
from cybertrace.domains.auth.schemas import LoginRequest, Me

IDLE_TIMEOUT = timedelta(minutes=30)
SESSION_LIFETIME = timedelta(hours=12)


@dataclass(frozen=True)
class Caller:
    """The logged-in user, and the only way for a service to open a transaction for them.

    A service opens the transaction and leaves it before it returns. The commit is therefore done,
    or has failed, before any response is sent. No connection is held between transactions.
    """

    engine: AsyncEngine
    me: Me

    def transaction(self) -> AbstractAsyncContextManager[AsyncConnection]:
        return user_transaction(self.engine, self.me.user_id)

    def case_transaction(self, case_id: UUID) -> AbstractAsyncContextManager[AsyncConnection]:
        return case_transaction(self.engine, self.me.user_id, case_id)


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def address_group(host: str) -> str:
    """An IPv6 user controls a whole /64 network, so count that as one address."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        network = ipaddress.IPv6Network((address, 64), strict=False)
        return str(address.ipv4_mapped or network)
    return str(address)


async def log_in(engine: AsyncEngine, login: LoginRequest, host: str, old_token: str | None) -> str:
    """Return the token of a new session. Every refusal of a password looks the same."""
    email = digest(login.email.lower())
    async with service_transaction(engine) as connection:
        allowed = await repo.begin_attempt(connection, email, address_group(host))
        user = await repo.find_login(connection, login.email)
    if not allowed:
        raise AppError("TOO_MANY_ATTEMPTS", "Too many attempts. Try again in 15 minutes.")
    password = login.password.get_secret_value()
    correct = await password_matches(user.password_hash if user else None, password)
    if not user or not correct or user.disabled:
        raise AppError("LOGIN_FAILED", "Email or password is wrong.")
    token = secrets.token_urlsafe(32)
    async with user_transaction(engine, user.user_id) as connection:
        if old_token:
            await repo.revoke_session(connection, digest(old_token))
        await repo.create_session(
            connection, digest(token), user.user_id, IDLE_TIMEOUT, SESSION_LIFETIME
        )
        await repo.record_login(connection, user.user_id, email)
    return token


async def find_caller(engine: AsyncEngine, token: str | None) -> Caller:
    me = None
    if token:
        async with service_transaction(engine) as connection:
            me = await repo.find_session(connection, digest(token))
    if not me:
        raise AppError("NOT_AUTHENTICATED", "Log in to continue.")
    return Caller(engine, me)


async def log_out(engine: AsyncEngine, token: str | None) -> None:
    if token:
        async with service_transaction(engine) as connection:
            await repo.revoke_session(connection, digest(token))
