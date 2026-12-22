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
        for login in LOGINS:
            if login.database is database:
                set_up_login(connection, login, passwords[login.password_setting])
        remove_other_logins(connection, database)
    # Losing the right to connect does not end a session that is already open.
    connection.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database()"
        " AND usesysid IS NOT NULL AND NOT has_database_privilege(usesysid, datid, 'CONNECT')"
    )


def remove_other_logins(connection: psycopg.Connection, database: Database) -> None:
    """Revoke direct grants of logins that belong elsewhere, then check that none can connect."""
    others = [login.name for login in LOGINS if login.database is not database]
    existing = "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)"
    for (name,) in connection.execute(existing, (others,)).fetchall():
        connection.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(
                sql.Identifier(database), sql.Identifier(name)
            )
        )
    still_allowed = connection.execute(
        existing + " AND has_database_privilege(oid, %s, 'CONNECT') ORDER BY 1",
        (others, database),
    ).fetchall()
    if still_allowed:
        raise LoginError(
            f"{', '.join(name for (name,) in still_allowed)} can still connect to {database}, "
            "through a group role or a grant made by another role. Revoke that and run again."
        )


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
