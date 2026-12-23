"""One tenant with a case, and a logged-in user for every kind of caller."""

from dataclasses import dataclass
from uuid import UUID, uuid4

import httpx
import psycopg
from pydantic import JsonValue

from tests.integration.api.conftest import PASSWORD_HASH, Api, User

ACTORS = ["lead", "member", "viewer", "non-member", "supervisor", "disabled", "other-tenant"]


@dataclass(frozen=True)
class People:
    tenant_id: UUID
    users: dict[str, User]
    tokens: dict[str, str]


@dataclass(frozen=True)
class World:
    case_id: UUID
    participant_id: UUID
    connection_id: UUID
    engagement_id: UUID
    thread_id: UUID
    dispatch_id: UUID

    def path(self, template: str) -> str:
        return template.format(**{name: str(value) for name, value in vars(self).items()})


def add_people(api: Api) -> People:
    """The supervisor is not a member of the case. The other tenant's user is a supervisor too."""
    tenant, other = uuid4(), uuid4()
    users = {name: User(uuid4(), f"{uuid4()}@example.com") for name in ACTORS}
    with api.admin() as admin:
        for tenant_id in (tenant, other):
            admin.execute(
                "INSERT INTO control.tenants (tenant_id, name) VALUES (%s, %s)",
                (tenant_id, str(tenant_id)),
            )
        for name, user in users.items():
            admin.execute(
                "INSERT INTO control.users"
                " (user_id, tenant_id, email, display_name, password_hash, role)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    user.user_id,
                    other if name == "other-tenant" else tenant,
                    user.email,
                    name,
                    PASSWORD_HASH,
                    "supervisor" if name in ("supervisor", "other-tenant") else "investigator",
                ),
            )
    tokens = {name: api.log_in(user) for name, user in users.items()}
    with api.admin() as admin:
        admin.execute(
            "UPDATE control.users SET disabled_at = now() WHERE user_id = %s",
            (users["disabled"].user_id,),
        )
    return People(tenant, users, tokens)


def add_connection(admin: psycopg.Connection, tenant_id: UUID, provider: str = "simulated") -> UUID:
    connection_id = uuid4()
    simulated = provider == "simulated"
    admin.execute(
        "INSERT INTO channel.connections (connection_id, tenant_id, provider, label, account_ref,"
        " secret_ref, environment, receive_mode, auth_state)"
        " VALUES (%s, %s, %s, 'shop', %s, 'planted_secret_name', %s, %s, %s)",
        (
            connection_id,
            tenant_id,
            provider,
            str(connection_id),
            "simulated" if simulated else "authorized_test",
            "fixture" if simulated else "webhook",
            "SIMULATED" if simulated else "PENDING_APPROVAL",
        ),
    )
    return connection_id


def add_world(api: Api, people: People) -> World:
    """A simulation case with one consenting participant and one PENDING engagement."""
    case_id, participant_id, engagement_id = uuid4(), uuid4(), uuid4()
    route_id, thread_id, dispatch_id = uuid4(), uuid4(), uuid4()
    lead = people.users["lead"].user_id
    with api.admin() as admin:
        connection_id = add_connection(admin, people.tenant_id)
        admin.execute(
            "INSERT INTO control.cases (case_id, tenant_id, case_ref, title, workspace, created_by)"
            " VALUES (%s, %s, %s, 'Test case', 'simulation', %s)",
            (case_id, people.tenant_id, str(case_id), lead),
        )
        for name in ("lead", "member", "viewer", "disabled"):
            admin.execute(
                "INSERT INTO control.case_members (case_id, user_id, role, granted_by)"
                " VALUES (%s, %s, %s, %s)",
                (case_id, people.users[name].user_id, name.replace("disabled", "lead"), lead),
            )
        admin.execute(
            "INSERT INTO control.test_participants"
            " (participant_id, case_id, label, consent_ref, consent_at)"
            " VALUES (%s, %s, 'A', 'FORM-1', now())",
            (participant_id, case_id),
        )
        admin.execute(
            "INSERT INTO control.engagements (engagement_id, tenant_id, case_id, participant_id,"
            " connection_id, objective, expires_at, created_by)"
            " VALUES (%s, %s, %s, %s, %s, 'test', now() + interval '1 day', %s)",
            (engagement_id, people.tenant_id, case_id, participant_id, connection_id, lead),
        )
        admin.execute(
            "INSERT INTO control.thread_routes (route_id, case_id, engagement_id, connection_id,"
            " provider_thread_ref, created_by) VALUES (%s, %s, %s, %s, 'thread-w', %s)",
            (route_id, case_id, engagement_id, connection_id, lead),
        )
        admin.execute(
            "INSERT INTO chat.threads (thread_id, case_id, engagement_id, route_id, connection_id,"
            " provider_thread_ref) VALUES (%s, %s, %s, %s, %s, 'thread-w')",
            (thread_id, case_id, engagement_id, route_id, connection_id),
        )
        admin.execute(
            "INSERT INTO chat.dispatches (dispatch_id, action_id, case_id, thread_id,"
            " engagement_id, kind, origin, actor_user_id, content_text, content_sha256, epoch)"
            " VALUES (%s, %s, %s, %s, %s, 'chat_message', 'investigator', %s, 'hi',"
            " sha256('hi'), 1)",
            (dispatch_id, uuid4(), case_id, thread_id, engagement_id, lead),
        )
    return World(case_id, participant_id, connection_id, engagement_id, thread_id, dispatch_id)


def send(
    api: Api, token: str, method: str, path: str, body: JsonValue = None, key: str | None = None
) -> httpx.Response:
    headers = api.cookie(token)
    if method == "POST":
        headers["Idempotency-Key"] = key or str(uuid4())
    return api.client.request(method, path, json=body, headers=headers)
