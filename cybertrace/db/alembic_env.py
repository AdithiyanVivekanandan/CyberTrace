"""Shared by the env.py file of both Alembic trees."""

from alembic import context
from psycopg.errors import LockNotAvailable
from sqlalchemy import URL, Connection, NullPool, create_engine, text
from sqlalchemy.exc import OperationalError

from cybertrace.core.config import DatabaseSettings
from cybertrace.db.errors import MigrationError
from cybertrace.db.logins import Database

MIGRATION_LOCK = 4_283_001
LOCK_TIMEOUT_S = 60
LOCK_HELP = (
    f"Another migration has held the lock for {LOCK_TIMEOUT_S} seconds. Nothing was changed by "
    "this run. Wait for the other one or stop it, then run again."
)


def run(database: Database) -> None:
    """Migrate one database as the superuser, which the baseline needs to create its roles."""
    if context.is_offline_mode():
        raise MigrationError("Offline mode is not supported: the baseline needs a connection.")
    settings = context.config.attributes.get("settings") or DatabaseSettings.load()
    host, port = settings.address(database)
    password = settings.passwords(["postgres_password"])["postgres_password"]
    url = URL.create("postgresql+psycopg", "postgres", password, host, port, database)
    engine = create_engine(
        url, poolclass=NullPool, hide_parameters=True, connect_args={"connect_timeout": 5}
    )
    with engine.connect() as connection:
        wait_for_turn(connection)
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


def wait_for_turn(connection: Connection) -> None:
    """Take this database's migration lock. Closing the connection releases it.

    The timeout stays for the migration itself, so a statement blocked by the running
    application fails and rolls back instead of waiting forever.
    """
    try:
        connection.execute(
            text("SELECT set_config('lock_timeout', :limit, false)"),
            {"limit": f"{LOCK_TIMEOUT_S}s"},
        )
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK})
    except OperationalError as error:
        if isinstance(error.orig, LockNotAvailable):
            raise MigrationError(LOCK_HELP) from error
        raise
    connection.commit()
