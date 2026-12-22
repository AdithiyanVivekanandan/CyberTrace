import psycopg
from psycopg.pq import DiagnosticField
from sqlalchemy import URL, event
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from cybertrace.core.config import DatabaseSettings
from cybertrace.db.logins import LOGINS, Database, Login

CONNECT_TIMEOUT_S = 5
POOL_WAIT_TIMEOUT_S = 5


def create_pool(login: Login, settings: DatabaseSettings) -> AsyncEngine:
    """Create one fixed-size pool. Connections open on first use."""
    host, port = settings.address(login.database)
    password = settings.passwords([login.password_setting])[login.password_setting]
    engine = create_async_engine(
        URL.create("postgresql+psycopg", login.name, password, host, port, login.database),
        pool_size=login.pool_size,
        max_overflow=0,
        pool_timeout=POOL_WAIT_TIMEOUT_S,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S, "application_name": login.name},
    )
    event.listen(engine.sync_engine, "handle_error", remove_error_text)
    return engine


def remove_error_text(context: ExceptionContext) -> None:
    """Remove everything from a failed statement's error that can quote the input it rejected.

    The original error is cleaned in place, because the raised one stays chained to it. The
    exception types, the SQLSTATE and the constraint name stay available to callers.
    """
    original = context.original_exception
    details = [type(original).__name__]
    if isinstance(original, psycopg.Error):
        kept = {
            DiagnosticField.SQLSTATE: original.sqlstate,
            DiagnosticField.CONSTRAINT_NAME: original.diag.constraint_name,
        }
        details += [value for value in kept.values() if value]
        # psycopg has no public way to drop the server's message. The tests check every field.
        original._info = {field: value.encode() for field, value in kept.items() if value}
        original._pgconn = None
    if isinstance(original, UnicodeEncodeError):
        original.object = ""
    safe_text = " ".join(details)
    original.args = (safe_text,)
    if context.sqlalchemy_exception:
        context.sqlalchemy_exception.args = (safe_text,)
        context.sqlalchemy_exception.params = None


def process_pools(process: str, settings: DatabaseSettings) -> dict[Database, AsyncEngine]:
    """Create the pools of one process. The caller disposes of them at shutdown."""
    return {
        login.database: create_pool(login, settings) for login in LOGINS if login.process == process
    }
