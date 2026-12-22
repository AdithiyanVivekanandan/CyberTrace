"""Creates one limited login per process in one database."""

import psycopg
from psycopg import sql

from cybertrace.db.errors import LoginError
from cybertrace.db.logins import LOGINS, Database, Login


def set_up_logins(
    connection: psycopg.Connection, database: Database, passwords: dict[str, str]
) -> None:
    """Create or correct every login of this database, in one transaction."""
    with connection.transaction():
        connection.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database))
        )
        for login in LOGINS:
            if login.database is database:
                set_up_login(connection, login, passwords[login.password_setting])


def set_up_login(connection: psycopg.Connection, login: Login, password: str) -> None:
    name, role = sql.Identifier(login.name), sql.Identifier(login.role)
    if not connection.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", (login.name,)
    ).fetchone():
        connection.execute(sql.SQL("CREATE ROLE {}").format(name))
    refuse_unexpected_roles(connection, login)
    # Hashed here, so the server never sees the password in a statement.
    verifier = connection.pgconn.encrypt_password(
        password.encode(), login.name.encode(), b"scram-sha-256"
    ).decode()
    connection.execute(
        sql.SQL(
            "ALTER ROLE {} LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION"
            " NOBYPASSRLS PASSWORD {}"
        ).format(name, sql.Literal(verifier))
    )
    connection.execute(sql.SQL("GRANT {} TO {}").format(role, name))
    connection.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(login.database), name)
    )
    # Set on the login: settings of a group role do not reach its members.
    for setting, seconds in (
        ("statement_timeout", login.statement_timeout_s),
        ("idle_in_transaction_session_timeout", login.idle_transaction_timeout_s),
    ):
        connection.execute(
            sql.SQL("ALTER ROLE {} SET {} = {}").format(
                name, sql.Identifier(setting), sql.Literal(f"{seconds}s")
            )
        )


def refuse_unexpected_roles(connection: psycopg.Connection, login: Login) -> None:
    rows = connection.execute(
        "SELECT roleid::regrole::text FROM pg_auth_members WHERE member = %s::regrole ORDER BY 1",
        (login.name,),
    ).fetchall()
    extra = [role for (role,) in rows if role != login.role]
    if extra:
        raise LoginError(
            f"{login.name} may only be in {login.role}, but is also in {', '.join(extra)}. "
            "Find out who granted that, revoke it, and run again."
        )
