from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import psycopg
import pytest

from cybertrace.db.logins import LOGINS, Database
from cybertrace.db.migrate import create_database, upgrade
from tests.conftest import PostgresServer, connect_login, start_postgres

NEW_TABLES = ["approved_sources", "idempotency_keys", "login_attempts", "sessions"]
WORKER = next(login for login in LOGINS if login.name == "case_worker")
CLAIM = "SELECT job_id, lease_token FROM work.claim_job(ARRAY['correlation'])"


def add_case(server: PostgresServer) -> UUID:
    tenant, user, case = uuid4(), uuid4(), uuid4()
    with server.connect_as_superuser(Database.CASE) as admin:
        admin.execute(
            "INSERT INTO control.tenants (tenant_id, name) VALUES (%s, %s)", (tenant, str(tenant))
        )
        admin.execute(
            "INSERT INTO control.users"
            " (user_id, tenant_id, email, display_name, password_hash, role)"
            " VALUES (%s, %s, %s, 'x', 'fake', 'investigator')",
            (user, tenant, f"{user}@example.invalid"),
        )
        admin.execute(
            "INSERT INTO control.cases"
            " (case_id, tenant_id, case_ref, title, category, workspace, created_by)"
            " VALUES (%s, %s, %s, 'x', 'undetermined', 'live', %s)",
            (case, tenant, str(case), user),
        )
    return case


def add_job(server: PostgresServer, case: UUID) -> UUID:
    job = uuid4()
    with server.connect_as_superuser(Database.CASE) as admin:
        admin.execute(
            "INSERT INTO work.jobs (job_id, case_id, work_key, job_type, payload)"
            " VALUES (%s, %s, %s, 'correlation', '{}')",
            (job, case, str(job)),
        )
    return job


@pytest.fixture
def no_other_jobs(migrated_server: PostgresServer) -> Iterator[PostgresServer]:
    yield migrated_server
    with migrated_server.connect_as_superuser(Database.CASE) as admin:
        admin.execute("DELETE FROM work.jobs WHERE job_type = 'correlation'")


def test_uncommitted_claim_blocks_only_its_own_case(no_other_jobs: PostgresServer) -> None:
    server = no_other_jobs
    busy, other = add_case(server), add_case(server)
    first, second = add_job(server, busy), add_job(server, busy)
    elsewhere = add_job(server, other)
    with (
        connect_login(server, WORKER) as one,
        connect_login(server, WORKER) as two,
    ):
        with one.transaction():
            claimed = one.execute(CLAIM).fetchone()
            assert claimed is not None
            assert claimed[0] == first
            other_claim = two.execute(CLAIM).fetchone()
            assert other_claim is not None
            assert other_claim[0] == elsewhere
            assert two.execute(CLAIM).fetchone() is None
        assert two.execute(CLAIM).fetchone() is None
        two.execute("SELECT work.complete_job(%s, %s, 'COMPLETE')", claimed)
        last = two.execute(CLAIM).fetchone()
        assert last is not None
        assert last[0] == second


def test_racing_workers_never_run_two_correlations_of_one_case(
    no_other_jobs: PostgresServer,
) -> None:
    server, workers, rounds = no_other_jobs, 6, 25
    case = add_case(server)
    for _ in range(workers):
        add_job(server, case)
    start, end = Barrier(workers), Barrier(workers)
    connections = [connect_login(server, WORKER) for _ in range(workers)]

    def put_back(connection: psycopg.Connection, job: UUID) -> None:
        with connection.transaction():
            connection.execute("SELECT set_config('app.case_id', %s, true)", (str(case),))
            connection.execute(
                "UPDATE work.jobs SET status = 'QUEUED', lease_token = NULL, lease_until = NULL,"
                " attempts = 0 WHERE job_id = %s",
                (job,),
            )

    def work(connection: psycopg.Connection) -> list[bool]:
        won = []
        for _ in range(rounds):
            start.wait(timeout=20)
            claimed = connection.execute(CLAIM).fetchone()
            won.append(claimed is not None)
            end.wait(timeout=20)
            if claimed:
                put_back(connection, claimed[0])
            start.wait(timeout=20)
        return won

    with ThreadPoolExecutor(max_workers=workers) as threads:
        results = list(threads.map(work, connections))
    for connection in connections:
        connection.close()
    assert [sum(wins) for wins in zip(*results, strict=True)] == [1] * rounds


def test_new_tables_give_each_role_only_what_it_needs(migrated_server: PostgresServer) -> None:
    with migrated_server.connect_as_superuser(Database.CASE) as admin:
        rows = admin.execute(
            "SELECT table_name, grantee, string_agg(DISTINCT privilege_type, ',')"
            " FROM (SELECT table_schema, table_name, grantee, privilege_type"
            "         FROM information_schema.table_privileges UNION"
            "       SELECT table_schema, table_name, grantee, privilege_type"
            "         FROM information_schema.column_privileges) AS granted"
            " WHERE table_schema = 'control' AND table_name = ANY(%s) AND grantee <> 'postgres'"
            " GROUP BY 1, 2 ORDER BY 1, 2",
            (NEW_TABLES,),
        ).fetchall()
        protected = admin.execute(
            "SELECT count(*) FROM pg_class WHERE relrowsecurity AND relforcerowsecurity"
            " AND relnamespace = 'control'::regnamespace AND relname = ANY(%s)",
            (NEW_TABLES,),
        ).fetchone()
    assert rows == [
        ("approved_sources", "ct_api", "INSERT,SELECT"),
        ("approved_sources", "ct_definer", "SELECT,UPDATE"),
        ("approved_sources", "ct_service", "SELECT"),
        ("idempotency_keys", "ct_api", "INSERT,SELECT,UPDATE"),
        ("login_attempts", "ct_definer", "DELETE,INSERT,SELECT"),
        ("sessions", "ct_definer", "DELETE,INSERT,SELECT,UPDATE"),
    ]
    assert protected == (len(NEW_TABLES),)


def test_upgrade_keeps_the_data_of_a_revision_3_database() -> None:
    with start_postgres() as server:
        settings = server.settings()
        for database in Database:
            create_database(settings, database)
            upgrade(settings, database, f"{database.tree}_0001")
        case = add_case(server)
        job = add_job(server, case)
        receipt = uuid4()
        with server.connect_as_superuser(Database.EVIDENCE) as admin:
            admin.execute(
                "INSERT INTO capture.receipts (receipt_id, tenant_id, connection_id, provider,"
                " environment, auth_method, media_type, raw_bytes, byte_length, sha256,"
                " collector_version) VALUES (%s, %s, %s, 'telegram', 'authorized_test', 'x', 'x',"
                " 'old', 3, sha256('old'), 'x')",
                (receipt, uuid4(), uuid4()),
            )
        for database in Database:
            upgrade(settings, database)
        with server.connect_as_superuser(Database.EVIDENCE) as admin:
            kept = admin.execute("SELECT receipt_id, raw_bytes FROM capture.receipts").fetchall()
        with server.connect_as_superuser(Database.CASE) as admin:
            jobs = admin.execute("SELECT job_id, case_id FROM work.jobs").fetchall()
    assert kept == [(receipt, b"old")]
    assert jobs == [(job, case)]
