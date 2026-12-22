import re
from typing import get_args

import pytest
from cybertrace_contracts import api, names

from cybertrace.db.logins import Database
from tests.conftest import PostgresServer

CHECKED_COLUMNS = [
    (Database.EVIDENCE, "capture.receipts", "provider", names.Provider),
    (Database.EVIDENCE, "capture.receipts", "environment", names.Environment),
    (Database.EVIDENCE, "capture.events", "kind", names.EventKind),
    (Database.EVIDENCE, "capture.events", "direction", names.Direction),
    (Database.EVIDENCE, "capture.events", "origin", names.Origin),
    (Database.CASE, "channel.connections", "provider", names.Provider),
    (Database.CASE, "channel.connections", "auth_state", names.ConnectionState),
    (Database.CASE, "control.engagements", "mode", names.EngagementMode),
    (Database.CASE, "control.cases", "category", names.FraudCategory),
    (Database.CASE, "chat.proposals", "action", names.ProposalAction),
    (Database.CASE, "chat.proposals", "status", names.ProposalStatus),
    (Database.CASE, "chat.dispatches", "status", names.DispatchStatus),
    (Database.CASE, "work.jobs", "status", names.JobStatus),
    (Database.CASE, "intel.observations", "obs_type", names.ObservationType),
    (Database.CASE, "intel.observations", "claim_type", names.ClaimType),
    (Database.CASE, "intel.observations", "polarity", names.Polarity),
    (Database.CASE, "intel.observations", "speaker_role", names.SpeakerRole),
    (Database.CASE, "intel.observations", "review_state", names.ReviewState),
    (Database.CASE, "intel.observation_sources", "source_kind", names.SourceKind),
    (Database.CASE, "intel.links", "relation_type", names.RelationType),
    (Database.CASE, "intel.link_versions", "strength", names.Strength),
    (Database.CASE, "intel.link_versions", "status", names.ReviewState),
]


def allowed_values(server: PostgresServer, database: Database, table: str, column: str) -> set[str]:
    """Read the values of a CHECK (column IN (...)) from the migrated database."""
    with server.connect_as_superuser(database) as admin:
        rows = admin.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = %s::regclass AND contype = 'c'",
            (table,),
        ).fetchall()
    lists = [row[0] for row in rows if row[0].startswith(f"CHECK (({column} = ANY (ARRAY[")]
    assert len(lists) == 1, lists
    return set(re.findall(r"'([^']+)'::text", lists[0]))


@pytest.mark.parametrize(("database", "table", "column", "contract"), CHECKED_COLUMNS)
def test_contract_names_match_the_database(
    migrated_server: PostgresServer, database: Database, table: str, column: str, contract: object
) -> None:
    assert set(get_args(contract)) == allowed_values(migrated_server, database, table, column)


def test_live_update_types_match_the_database(migrated_server: PostgresServer) -> None:
    types = {
        name
        for update in api.Update.__subclasses__()
        for name in get_args(update.model_fields["event_type"].annotation)
    }
    expected = allowed_values(migrated_server, Database.CASE, "audit.ui_events", "event_type")
    assert types == expected
