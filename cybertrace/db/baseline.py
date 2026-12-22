"""Applies the frozen baseline SQL files exactly as they are."""

import hashlib
from pathlib import Path

import psycopg
from sqlalchemy import Connection

from cybertrace.db.errors import MigrationError

ROOT = Path(__file__).parents[2]


def read_baseline(file: str) -> bytes:
    """Return the file after checking it against the recorded digest."""
    path = f"db/baseline/{file}"
    recorded = {}
    for line in (ROOT / "db/baseline.sha256").read_text().splitlines():
        digest, name = line.split()
        recorded[name] = digest
    content = (ROOT / path).read_bytes()
    if hashlib.sha256(content).hexdigest() != recorded.get(path):
        raise MigrationError(f"{path} does not match db/baseline.sha256. Nothing was applied.")
    return content


def apply_baseline(bind: Connection, file: str, schema: str, tree: str, revision: str) -> None:
    """Run a baseline file on its own raw connection.

    The file holds its own BEGIN and COMMIT, so it applies completely or not at all. Alembic
    records the version afterwards. A crash between the two is detected on the next run.
    """
    content = read_baseline(file)
    pooled = bind.engine.raw_connection()
    try:
        connection = pooled.driver_connection
        if not isinstance(connection, psycopg.Connection):
            raise MigrationError("migrations need the psycopg driver")
        connection.autocommit = True
        if connection.execute("SELECT to_regnamespace(%s)", (schema,)).fetchone() != (None,):
            raise MigrationError(
                f"The database already has the schema '{schema}' but no recorded version. An "
                "earlier run probably stopped just before recording it. If the database holds "
                "nothing you need, drop it and run again. Otherwise compare it with "
                f"db/baseline/{file}, then run: uv run alembic -n {tree} stamp {revision}"
            )
        connection.execute(content)
    finally:
        pooled.close()


def refuse_downgrade() -> None:
    raise MigrationError(
        "Revision one has no downgrade. Restore a backup, or drop the database and migrate again."
    )
