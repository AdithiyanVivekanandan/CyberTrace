"""The expected access is written out here, not read from the code it checks."""

import sys
import time

import psycopg
import pytest

from cybertrace.db.errors import LoginError
from cybertrace.db.logins import LOGINS, Login
from cybertrace.db.migrate import migrate
from tests.conftest import PostgresServer, start_postgres

# login: (direct roles, inherited roles, databases, statement timeout, idle transaction timeout)
EXPECTED = {
    "case_api": (["ct_api"], [], ["case_db"], "5s", "10s"),
    "case_capture": (["ct_capture_lookup"], [], ["case_db"], "2s", "10s"),
    "case_dispatcher": (["ct_dispatcher"], ["ct_service"], ["case_db"], "5s", "10s"),
    "case_reconciler": (["ct_worker"], ["ct_service"], ["case_db"], "30s", "30s"),
    "case_relay": (["ct_relay"], ["ct_service"], ["case_db"], "5s", "10s"),
    "case_worker": (["ct_worker"], ["ct_service"], ["case_db"], "30s", "30s"),
    "evidence_api": (["ct_evidence_download"], [], ["evidence_db"], "5s", "10s"),
    "evidence_capture": (["ct_capture"], [], ["evidence_db"], "2s", "10s"),
    "evidence_dispatcher": (["ct_capture"], [], ["evidence_db"], "5s", "10s"),
    "evidence_relay": (["ct_relay"], ["ct_service"], ["evidence_db"], "5s", "10s"),
    "evidence_seal": (["ct_seal"], [], ["evidence_db"], "30s", "30s"),
    "evidence_worker": (["ct_evidence_reader"], [], ["evidence_db"], "30s", "30s"),
}

ACCESS_SQL = """
WITH RECURSIVE member(login, role, depth) AS (
  SELECT l.oid, m.roleid, 1 FROM pg_roles l JOIN pg_auth_members m ON m.member = l.oid
   WHERE l.rolcanlogin
  UNION
  SELECT member.login, m.roleid, depth + 1
    FROM member JOIN pg_auth_members m ON m.member = member.role
)
SELECT l.rolname,
       ARRAY(SELECT role::regrole::text FROM member WHERE login = l.oid AND depth = 1 ORDER BY 1),
       ARRAY(SELECT role::regrole::text FROM member WHERE login = l.oid AND depth > 1 ORDER BY 1),
       ARRAY(SELECT datname::text FROM pg_database WHERE datname IN ('evidence_db', 'case_db')
              AND has_database_privilege(l.oid, oid, 'CONNECT') ORDER BY 1),
       l.rolsuper OR l.rolbypassrls OR l.rolcreatedb OR l.rolcreaterole OR l.rolreplication
  FROM pg_roles l WHERE l.rolcanlogin AND l.rolname <> 'postgres' ORDER BY 1
"""


def connect(server: PostgresServer, login: Login, database: str) -> psycopg.Connection:
    return psycopg.connect(
        host="127.0.0.1",
        port=server.port,
        user=login.name,
        password=f"fake-{login.name}",
        dbname=database,
        connect_timeout=5,
        autocommit=True,
    )


def test_every_login_has_exactly_the_expected_access(
    migrated_server: PostgresServer, capsys: pytest.CaptureFixture[str]
) -> None:
    with migrated_server.connect_as_superuser() as connection:
        rows = connection.execute(ACCESS_SQL).fetchall()
    with capsys.disabled():
        sys.stdout.write(f"\n{'login':<21}{'role':<22}{'inherited':<12}database\n")
        for login, direct, inherited, databases, _ in rows:
            cells = [",".join(items) or "-" for items in (direct, inherited, databases)]
            sys.stdout.write(f"{login:<21}{cells[0]:<22}{cells[1]:<12}{cells[2]}\n")
    expected = {name: value[:3] for name, value in EXPECTED.items()}
    assert {row[0]: tuple(row[1:4]) for row in rows} == expected
    assert [row[0] for row in rows if row[4]] == [], "a runtime login has a powerful attribute"


def test_bypass_role_cannot_log_in(migrated_server: PostgresServer) -> None:
    with migrated_server.connect_as_superuser() as connection:
        rows = connection.execute(
            "SELECT rolname FROM pg_roles WHERE rolcanlogin AND (rolsuper OR rolbypassrls)"
        ).fetchall()
    assert rows == [("postgres",)]


@pytest.mark.parametrize("login", LOGINS, ids=lambda login: login.name)
def test_login_works_in_its_own_database_only(
    migrated_server: PostgresServer, login: Login
) -> None:
    other = "case_db" if login.database == "evidence_db" else "evidence_db"
    with connect(migrated_server, login, login.database) as connection:
        statement = connection.execute("SHOW statement_timeout").fetchone()
        idle = connection.execute("SHOW idle_in_transaction_session_timeout").fetchone()
    assert (statement, idle) == ((EXPECTED[login.name][3],), (EXPECTED[login.name][4],))
    with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
        connect(migrated_server, login, other)


def test_statement_timeout_stops_a_slow_query(migrated_server: PostgresServer) -> None:
    capture = next(login for login in LOGINS if login.name == "case_capture")
    started = time.monotonic()
    with (
        connect(migrated_server, capture, "case_db") as connection,
        pytest.raises(psycopg.errors.QueryCanceled),
    ):
        connection.execute("SELECT pg_sleep(20)")
    assert time.monotonic() - started < 10


def test_unexpected_role_stops_the_setup_and_a_rerun_removes_powers() -> None:
    with start_postgres() as server:
        settings = server.settings()
        migrate(settings)
        with server.connect_as_superuser() as connection:
            connection.execute("ALTER ROLE case_api BYPASSRLS")
            migrate(settings)
            bypass = connection.execute(
                "SELECT rolbypassrls FROM pg_roles WHERE rolname = 'case_api'"
            ).fetchone()
            assert bypass == (False,)
            connection.execute("GRANT ct_worker TO case_api")
        with pytest.raises(LoginError, match=r"case_api.*ct_worker"):
            migrate(settings)


def test_rerun_ends_sessions_that_lost_access_and_refuses_indirect_access() -> None:
    relay = next(login for login in LOGINS if login.name == "evidence_relay")
    with start_postgres() as server, server.connect_as_superuser() as admin:
        settings = server.settings()
        migrate(settings)
        admin.execute("GRANT CONNECT ON DATABASE case_db TO PUBLIC")
        intruder = connect(server, relay, "case_db")
        migrate(settings)
        with pytest.raises(psycopg.OperationalError):
            intruder.execute("SELECT 1")
        intruder.close()

        admin.execute("GRANT CONNECT ON DATABASE case_db TO ct_relay")
        with pytest.raises(LoginError, match="evidence_relay can still connect to case_db"):
            migrate(settings)
