"""One tenant with a case, and a logged-in user for every kind of caller."""

from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

import httpx
import psycopg
from pydantic import JsonValue

from tests.integration.api.conftest import PASSWORD_HASH, Api, User
from tests.integration.evidence import add_event
from tests.integration.scene import Scene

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
    # What the review screens show. Set by add_world.
    route_id: UUID = field(default_factory=uuid4)
    event_id: UUID = field(default_factory=uuid4)
    receipt_id: UUID = field(default_factory=uuid4)
    proposal_id: UUID = field(default_factory=uuid4)
    account_id: UUID = field(default_factory=uuid4)
    observation_id: UUID = field(default_factory=uuid4)
    link_id: UUID = field(default_factory=uuid4)
    source_id: UUID = field(default_factory=uuid4)
    snapshot_id: UUID = field(default_factory=uuid4)
    report_id: UUID = field(default_factory=uuid4)
    export_id: UUID = field(default_factory=uuid4)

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
    world = World(case_id, participant_id, connection_id, engagement_id, thread_id, dispatch_id)
    with api.admin() as admin:
        admin.execute(
            "INSERT INTO control.approved_sources (source_id, case_id, url, scope, requested_by)"
            " VALUES (%s, %s, 'https://shop.example/', 'page', %s)",
            (world.source_id, case_id, lead),
        )
        add_report(admin, world, lead)
    world = replace(world, route_id=route_id)
    return add_findings(api, scene_of(api, people, world), world)


def add_report(admin: psycopg.Connection, world: World, lead: UUID) -> None:
    """A finished final report of an empty snapshot, ready to be released."""
    admin.execute(
        "INSERT INTO reports.snapshots (snapshot_id, case_id, inputs_frozen_at, input_count,"
        " rule_version, created_by) VALUES (%s, %s, now(), 0, '1', %s)",
        (world.snapshot_id, world.case_id, lead),
    )
    admin.execute(
        "UPDATE reports.snapshots SET status = 'READY' WHERE snapshot_id = %s",
        (world.snapshot_id,),
    )
    admin.execute(
        "INSERT INTO reports.report_versions (report_id, case_id, snapshot_id, version, kind)"
        " VALUES (%s, %s, %s, 1, 'final')",
        (world.report_id, world.case_id, world.snapshot_id),
    )
    admin.execute(
        "INSERT INTO reports.exports (export_id, case_id, report_id, format, file_ref, sha256,"
        " byte_length, exported_by, content)"
        " VALUES (%s, %s, %s, 'pdf', 'db:x', sha256('pdf'), 3, %s, 'pdf')",
        (world.export_id, world.case_id, world.report_id, lead),
    )


def scene_of(api: Api, people: People, world: World) -> Scene:
    """The world as the helpers that add events see it."""
    return Scene(
        api.database,
        people.tenant_id,
        people.users["lead"].user_id,
        world.case_id,
        world.participant_id,
        world.connection_id,
        world.engagement_id,
        world.route_id,
        "thread-w",
    )


def send(
    api: Api, token: str, method: str, path: str, body: JsonValue = None, key: str | None = None
) -> httpx.Response:
    headers = api.cookie(token)
    if method == "POST":
        headers["Idempotency-Key"] = key or str(uuid4())
    return api.client.request(method, path, json=body, headers=headers)


# The words of the one message in every world, and the reply held for review.
MESSAGE = "call 98765 43210"
DRAFT = "Which company is this?"


def add_findings(api: Api, scene: Scene, world: World) -> World:
    """A captured message with its turn, a held reply, a finding, a link and a profile."""
    world = replace(world, event_id=add_event(scene, MESSAGE))
    with scene.evidence_db() as evidence:
        row = evidence.execute(
            "SELECT first_receipt_id FROM capture.events WHERE event_id = %s", (world.event_id,)
        ).fetchone()
        assert row
        world = replace(world, receipt_id=row[0])
        # The rows below stand in for the relay, so it must not take this event up again.
        evidence.execute("DELETE FROM transport.outbox WHERE event_id = %s", (world.event_id,))
    with api.admin() as admin, admin.transaction():
        values = vars(world) | {
            "tenant_id": scene.tenant_id,
            "text": MESSAGE,
            "draft": DRAFT,
            "extraction_id": uuid4(),
            "other_id": uuid4(),
        }
        for statement in FINDINGS:
            admin.execute(statement.encode(), values)
    return world


FINDINGS = (
    "INSERT INTO work.inbox (tenant_id, event_id, case_id, thread_id, kind, origin, capture_seq,"
    " text_sha256) VALUES (%(tenant_id)s, %(event_id)s, %(case_id)s, %(thread_id)s,"
    " 'message_received', 'simulation', 1, sha256(convert_to(%(text)s, 'UTF8')))",
    "INSERT INTO chat.accounts (account_id, case_id, provider, connection_id,"
    " provider_account_ref, kind) VALUES"
    " (%(account_id)s, %(case_id)s, 'simulated', %(connection_id)s, 'seller', 'participant'),"
    " (%(other_id)s, %(case_id)s, 'simulated', %(connection_id)s, 'helper', 'participant')",
    "INSERT INTO chat.turns (turn_id, case_id, thread_id, seq, event_id, event_kind,"
    " event_revision, text_sha256, direction, origin, author_account_id, captured_at)"
    " VALUES (gen_random_uuid(), %(case_id)s, %(thread_id)s, 1, %(event_id)s,"
    " 'message_received', 1, sha256(convert_to(%(text)s, 'UTF8')), 'inbound', 'simulation',"
    " %(account_id)s, now())",
    "INSERT INTO chat.proposals (proposal_id, case_id, thread_id, engagement_id, action,"
    " reason_code, draft_text, draft_sha256, based_on_timeline_version, context_event_ids, epoch,"
    " status, policy_result, expires_at) VALUES (%(proposal_id)s, %(case_id)s, %(thread_id)s,"
    " %(engagement_id)s, 'draft', 'ASK_DETAILS', %(draft)s,"
    " sha256(convert_to(%(draft)s, 'UTF8')), 0, ARRAY[%(event_id)s]::uuid[], 1, 'NEEDS_REVIEW',"
    " '{\"reasons\": [\"NOT_ALLOWED_AUTO_REPLY\"]}', now() + interval '1 hour')",
    "INSERT INTO intel.extractions (extraction_id, case_id, event_id, event_revision,"
    " text_sha256, processor_version, state, observation_count) VALUES (%(extraction_id)s,"
    " %(case_id)s, %(event_id)s, 1, sha256(convert_to(%(text)s, 'UTF8')), 'test', 'COMPLETE', 1)",
    "INSERT INTO intel.observations (observation_id, case_id, extraction_id, origin, obs_type,"
    " raw_value, normalized_value, claim_type, polarity, speaker_role, about_account_id) VALUES"
    " (%(observation_id)s, %(case_id)s, %(extraction_id)s, 'extracted', 'phone', '98765 43210',"
    " '+919876543210', 'claimed', 'affirmed', 'participant', %(account_id)s)",
    "INSERT INTO intel.observation_sources (case_id, observation_id, event_id, text_sha256,"
    " start_cp, end_cp, excerpt) VALUES (%(case_id)s, %(observation_id)s, %(event_id)s,"
    " sha256(convert_to(%(text)s, 'UTF8')), 5, 16, '98765 43210')",
    "INSERT INTO intel.links (link_id, case_id, account_a, account_b, relation_type, basis_type,"
    " basis_value) VALUES (%(link_id)s, %(case_id)s,"
    " least(%(account_id)s::uuid, %(other_id)s::uuid),"
    " greatest(%(account_id)s::uuid, %(other_id)s::uuid), 'shared_contact_claim', 'phone',"
    " '+919876543210')",
    "INSERT INTO intel.link_versions (case_id, link_id, revision, rule_version, strength,"
    " explanation) VALUES (%(case_id)s, %(link_id)s, 1, 'test', 'exact', 'Same number.')",
    "INSERT INTO intel.link_support (case_id, link_id, revision, observation_id, role) VALUES"
    " (%(case_id)s, %(link_id)s, 1, %(observation_id)s, 'supports')",
    "INSERT INTO intel.account_profile_versions (case_id, account_id, version, content) VALUES"
    " (%(case_id)s, %(account_id)s, 1, '{}')",
)
