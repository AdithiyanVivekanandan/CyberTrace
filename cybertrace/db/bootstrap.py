"""Creates one limited login per process in one database."""

import psycopg
from psycopg import sql

from cybertrace.db.errors import LoginError
from cybertrace.db.logins import LOGINS, Database, Login


def set_up_logins(
    connection: psycopg.Connection, database: Database, passwords: dict[str, str]
) -> None:
    """Create or correct every login of this database, in one transaction.

    Nobody can use a new login before the access check has passed, because a failed check
    rolls the login back.
    """
    with connection.transaction():
        for login in LOGINS:
            if login.database is database:
                set_up_login(connection, login, passwords[login.password_setting])
        check_database_access(connection)
    # Losing the right to connect does not end a session that is already open.
    connection.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = ANY(%s)"
        " AND usesysid IS NOT NULL AND NOT has_database_privilege(usesysid, datid, 'CONNECT')",
        (list(Database),),
    )


def check_database_access(connection: psycopg.Connection) -> None:
    """Check that no login on this server can connect to the other database.

    Both databases are checked every time, because a new login can inherit an old grant on
    either. Direct grants are revoked. Anything indirect needs a person to look at it.
    """
    rows = connection.execute(
        "SELECT rolname, datname FROM pg_roles, pg_database"
        " WHERE rolname = ANY(%s) AND datname = ANY(%s) ORDER BY 1",
        ([login.name for login in LOGINS], list(Database)),
    ).fetchall()
    own = {login.name: login.database for login in LOGINS}
    for name, database in rows:
        if own[name] == database:
            continue
        connection.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(
                sql.Identifier(database), sql.Identifier(name)
            )
        )
        allowed = connection.execute(
            "SELECT has_database_privilege(%s, %s, 'CONNECT')", (name, database)
        ).fetchone()
        if allowed != (False,):
            raise LoginError(
                f"{name} can still connect to {database}, through a group role or a grant made "
                "by another role. Revoke that and run again."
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
