"""A case with a running engagement and one routed conversation, set up directly in case_db."""

from dataclasses import dataclass
from uuid import UUID, uuid4

import psycopg

from cybertrace.db.logins import Database
from tests.conftest import PostgresServer


@dataclass(frozen=True)
class Scene:
    server: PostgresServer
    tenant_id: UUID
    user_id: UUID
    case_id: UUID
    participant_id: UUID
    connection_id: UUID
    engagement_id: UUID
    route_id: UUID
    thread_ref: str

    def case_db(self) -> psycopg.Connection:
        return self.server.connect_as_superuser(Database.CASE)

    def evidence_db(self) -> psycopg.Connection:
        return self.server.connect_as_superuser(Database.EVIDENCE)


def add_scene(
    server: PostgresServer,
    provider: str = "simulated",
    receive_mode: str = "fixture",
    mode: str = "ACTIVE",
    thread_ref: str = "1001",
    account_ref: str | None = None,
) -> Scene:
    tenant, user, case, participant, connection, engagement, route = (uuid4() for _ in range(7))
    simulated = provider == "simulated"
    with server.connect_as_superuser(Database.CASE) as admin, admin.transaction():
        admin.execute(
            "INSERT INTO control.tenants (tenant_id, name) VALUES (%s, %s)", (tenant, str(tenant))
        )
        admin.execute(
            "INSERT INTO control.users (user_id, tenant_id, email, display_name, password_hash,"
            " role) VALUES (%s, %s, %s, 'Lead', 'fake', 'investigator')",
            (user, tenant, f"{user}@example.com"),
        )
        admin.execute(
            "INSERT INTO control.cases (case_id, tenant_id, case_ref, title, workspace, created_by)"
            " VALUES (%s, %s, 'REF', 'Test', %s, %s)",
            (case, tenant, "simulation" if simulated else "live", user),
        )
        admin.execute(
            "INSERT INTO control.case_members (case_id, user_id, role, granted_by)"
            " VALUES (%s, %s, 'lead', %s)",
            (case, user, user),
        )
        admin.execute(
            "INSERT INTO control.test_participants"
            " (participant_id, case_id, label, consent_ref, consent_at)"
            " VALUES (%s, %s, 'A', 'FORM-1', now())",
            (participant, case),
        )
        admin.execute(
            "INSERT INTO channel.connections (connection_id, tenant_id, provider, label,"
            " account_ref, secret_ref, environment, receive_mode, auth_state)"
            " VALUES (%s, %s, %s, 'Test', %s, 'test_bot', %s, %s, %s)",
            (
                connection,
                tenant,
                provider,
                account_ref or str(connection),
                "simulated" if simulated else "authorized_test",
                receive_mode,
                "SIMULATED" if simulated else "CONNECTED",
            ),
        )
        admin.execute(
            "INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id,"
            " connection_id, objective, reply_allowed, expires_at, created_by)"
            " VALUES (%s, %s, %s, %s, %s, 'test', true, now() + interval '1 day', %s)",
            (engagement, tenant, case, participant, connection, user),
        )
        admin.execute(
            "UPDATE control.engagements SET mode = %s, approved_by = %s WHERE engagement_id = %s",
            (mode, user, engagement),
        )
        admin.execute(
            "INSERT INTO control.thread_routes (route_id, case_id, engagement_id, connection_id,"
            " provider_thread_ref, created_by) VALUES (%s, %s, %s, %s, %s, %s)",
            (route, case, engagement, connection, thread_ref, user),
        )
    return Scene(server, tenant, user, case, participant, connection, engagement, route, thread_ref)
