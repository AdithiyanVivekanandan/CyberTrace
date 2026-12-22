from collections.abc import Mapping
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.db.logins import Database
from cybertrace.evidence.reader import (
    EvidenceMismatchError,
    EvidenceNotFoundError,
    EvidenceReader,
)
from tests.conftest import PostgresServer
from tests.integration.evidence import add_event, relay_all, with_engines
from tests.integration.relay.test_relay import alerts
from tests.integration.scene import Scene, add_scene

TEXT = "UPI: asha@ybl வணக்கம் 😀"


@pytest.fixture
def scene(migrated_server: PostgresServer) -> Scene:
    return add_scene(migrated_server)


def read(scene: Scene, *events: UUID) -> dict[UUID, str | None]:
    async def run(engines: Mapping[Database, AsyncEngine]) -> dict[UUID, str | None]:
        return await EvidenceReader(engines).read_texts(scene.case_id, list(events), "extraction")

    return with_engines(scene.server, "worker", run)


def custody(*events: UUID, scene: Scene) -> list[tuple[str, str, str, str, UUID | None]]:
    with scene.evidence_db() as admin:
        return admin.execute(
            "SELECT actor_id, action, purpose, result, case_id FROM capture.custody"
            " WHERE target_id = ANY (%s) ORDER BY entry_id",
            (list(events),),
        ).fetchall()


def test_text_is_returned_exactly_and_the_read_is_recorded(scene: Scene) -> None:
    first, second = add_event(scene, TEXT), add_event(scene, None)
    relay_all(scene.server)
    assert read(scene, first, second) == {first: TEXT, second: None}
    entry = ("evidence_worker", "read", "extraction", "ok", scene.case_id)
    assert custody(first, second, scene=scene) == [entry, entry]
    assert alerts(scene) == []


@pytest.mark.parametrize("side", ["evidence_db", "case_db"])
def test_a_digest_mismatch_stops_everything(scene: Scene, side: str) -> None:
    changed, intact = add_event(scene, TEXT), add_event(scene, "intact")
    relay_all(scene.server)
    if side == "case_db":
        with scene.case_db() as admin:
            admin.execute(
                "UPDATE work.inbox SET text_sha256 = sha256('x') WHERE event_id = %s", (changed,)
            )
    else:
        # A database owner replaces the text and its digest, so evidence_db alone looks right.
        with scene.evidence_db() as admin, admin.transaction():
            admin.execute("SET LOCAL session_replication_role = replica")
            admin.execute(
                "UPDATE capture.events SET canonical_text = 'forged',"
                " text_sha256 = sha256('forged') WHERE event_id = %s",
                (changed,),
            )
    with pytest.raises(EvidenceMismatchError):
        read(scene, intact, changed)
    assert [entry[3] for entry in custody(intact, changed, scene=scene)] == ["ok", "mismatch"]
    assert alerts(scene) == ["evidence_mismatch"]


def test_another_case_gets_nothing(scene: Scene, migrated_server: PostgresServer) -> None:
    other = add_scene(migrated_server)
    event, not_relayed_yet = add_event(other, TEXT), uuid4()
    relay_all(scene.server)
    for wanted in (event, not_relayed_yet):
        with pytest.raises(EvidenceNotFoundError):
            read(scene, wanted)
        [(*_, result, case_id)] = custody(wanted, scene=scene)
        assert (result, case_id) == ("denied", scene.case_id)
    assert alerts(scene) == []


def test_reads_are_limited(scene: Scene) -> None:
    with pytest.raises(ValueError, match="at most 200"):
        read(scene, *(uuid4() for _ in range(201)))
