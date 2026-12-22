import psycopg
from alembic.util import CommandError


class MigrationError(CommandError):
    """A migration cannot go on. The message is written for the operator and holds no secret."""


class LoginError(MigrationError):
    """The logins on the server are not what the design allows."""


def sqlstate(error: Exception) -> str | None:
    """The database's error code, also when SQLAlchemy has wrapped the error."""
    original = getattr(error, "orig", None) or error
    return original.sqlstate if isinstance(original, psycopg.Error) else None
