from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from cybertrace.core.config import DatabaseSettings
from cybertrace.db.logins import LOGINS, Database, Login

CONNECT_TIMEOUT_S = 5
POOL_WAIT_TIMEOUT_S = 5


def create_pool(login: Login, settings: DatabaseSettings) -> AsyncEngine:
    """Create one fixed-size pool. Connections open on first use."""
    host, port = settings.address(login.database)
    password = settings.passwords([login.password_setting])[login.password_setting]
    return create_async_engine(
        URL.create("postgresql+psycopg", login.name, password, host, port, login.database),
        pool_size=login.pool_size,
        max_overflow=0,
        pool_timeout=POOL_WAIT_TIMEOUT_S,
        pool_pre_ping=True,
        hide_parameters=True,  # Error text must not carry message text or secrets.
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S, "application_name": login.name},
    )


def process_pools(process: str, settings: DatabaseSettings) -> dict[Database, AsyncEngine]:
    """Create the pools of one process. The caller disposes of them at shutdown."""
    return {
        login.database: create_pool(login, settings) for login in LOGINS if login.process == process
    }
