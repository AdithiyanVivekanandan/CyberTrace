"""Builds or upgrades both databases, then sets up the logins. Run: make migrate"""

import logging
import sys

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql

from cybertrace.core.config import DatabaseSettings, SettingsError
from cybertrace.core.logging import LogEvent, configure_logging
from cybertrace.db.alembic_env import LOCK_HELP, LOCK_TIMEOUT_S, MIGRATION_LOCK
from cybertrace.db.baseline import ROOT
from cybertrace.db.bootstrap import set_up_logins
from cybertrace.db.errors import MigrationError
from cybertrace.db.logins import LOGINS, Database
from cybertrace.worker.checkpoints import create_tables as create_checkpoint_tables

logger = logging.getLogger(__name__)


class MigrateEvent(LogEvent):
    EVIDENCE_READY = "migrate.evidence_db_ready"
    CASE_READY = "migrate.case_db_ready"


READY = {Database.EVIDENCE: MigrateEvent.EVIDENCE_READY, Database.CASE: MigrateEvent.CASE_READY}


def connect(settings: DatabaseSettings, database: Database, name: str) -> psycopg.Connection:
    """Connect as the superuser to the server that holds this database."""
    host, port = settings.address(database)
    try:
        return psycopg.connect(
            host=host,
            port=port,
            user="postgres",
            password=settings.passwords(["postgres_password"])["postgres_password"],
            dbname=name,
            connect_timeout=5,
            options=f"-c lock_timeout={LOCK_TIMEOUT_S}s",
            autocommit=True,
        )
    except psycopg.OperationalError as error:
        raise MigrationError(
            f"Cannot connect to {host}:{port} as postgres. Check that 'make up' worked and that "
            "POSTGRES_PASSWORD is the one the data volume was created with."
        ) from error


def create_database(settings: DatabaseSettings, database: Database) -> None:
    """Create the database if it is missing, and close it to everyone not granted access.

    It accepts no connections until public access is gone. A run that stopped halfway is
    completed by the next one.
    """
    name = sql.Identifier(database)
    with connect(settings, database, "postgres") as connection:
        found = connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        if not found.fetchone():
            connection.execute(
                sql.SQL(
                    "CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8' LOCALE 'C.UTF-8'"
                    " ALLOW_CONNECTIONS false"
                ).format(name)
            )
        with connection.transaction():
            connection.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(name))
            connection.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS true").format(name))


def wait_for_turn(connection: psycopg.Connection) -> None:
    """Take the lock that makes simultaneous runs take turns. Closing releases it."""
    try:
        connection.execute("SELECT set_config('lock_timeout', %s, false)", (f"{LOCK_TIMEOUT_S}s",))
        connection.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK,))
    except psycopg.errors.LockNotAvailable as error:
        raise MigrationError(LOCK_HELP) from error


def alembic_config(settings: DatabaseSettings, database: Database) -> Config:
    config = Config(ROOT / "alembic.ini", ini_section=database.tree)
    config.attributes["settings"] = settings
    return config


def upgrade(settings: DatabaseSettings, database: Database, revision: str = "head") -> None:
    command.upgrade(alembic_config(settings, database), revision)


def migrate(settings: DatabaseSettings) -> None:
    passwords = settings.passwords([login.password_setting for login in LOGINS])
    # Roles belong to the whole server, so one lock covers both databases.
    with connect(settings, Database.EVIDENCE, "postgres") as lock:
        wait_for_turn(lock)
        for database in Database:
            create_database(settings, database)
            upgrade(settings, database)
        # Both databases must be closed to the public before access to them can be checked.
        for database in Database:
            with connect(settings, database, database) as connection:
                set_up_logins(connection, database, passwords)
            logger.info(READY[database])
        create_checkpoint_tables(settings)


def main() -> None:
    configure_logging("INFO")
    try:
        migrate(DatabaseSettings.load())
    except (MigrationError, SettingsError) as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
