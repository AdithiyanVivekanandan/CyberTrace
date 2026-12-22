"""Shared by the env.py file of both Alembic trees."""

from alembic import context
from sqlalchemy import URL, NullPool, create_engine, text

from cybertrace.core.config import DatabaseSettings
from cybertrace.db.errors import MigrationError
from cybertrace.db.logins import Database

MIGRATION_LOCK = 4_283_001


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
        # Two migrations of one database take turns. Closing the connection releases the lock.
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK})
        connection.commit()
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
