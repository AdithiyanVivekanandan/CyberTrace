"""A receipt belongs to one case's upload of one file, also when attempts overlap or stop."""

import asyncio
from asyncio import CancelledError
from collections.abc import Mapping
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.capture import documents
from cybertrace.capture.fetch import Fetcher
from cybertrace.capture.parsing import Kind
from cybertrace.db.logins import Database
from tests.conftest import PostgresServer
from tests.integration.evidence import with_engines
from tests.integration.intake.test_uploads import count, live_scene
from tests.integration.scene import Scene
from tests.unit.pdfs import pdf


def second_case(scene: Scene) -> UUID:
    """Another open case of the same tenant, so it shares the upload connection."""
    case_id = uuid4()
    with scene.case_db() as case:
        case.execute(
            "INSERT INTO control.cases (case_id, tenant_id, case_ref, title, workspace, created_by)"
            " VALUES (%s, %s, 'REF-2', 'Other', 'live', %s)",
            (case_id, scene.tenant_id, scene.user_id),
        )
    return case_id


def test_an_interrupted_upload_does_not_lend_its_receipt_to_another_case(
    migrated_server: PostgresServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = live_scene(migrated_server)
    other = second_case(scene)
    data = pdf("A synthetic document")

    async def interrupted(*_: object) -> list[str]:
        raise CancelledError

    async def upload(engines: Mapping[Database, AsyncEngine]) -> None:
        intake = documents.Intake(engines, Fetcher())
        with monkeypatch.context() as patches:
            patches.setattr(documents, "read_pages", interrupted)
            with pytest.raises(CancelledError):
                await intake.upload(scene.case_id, data)
        await intake.upload(other, data)

    with_engines(migrated_server, "capture", upload)
    assert count(scene, "receipts") == 2


def test_two_first_uploads_at_once_store_one_receipt(
    migrated_server: PostgresServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = live_scene(migrated_server)
    data = pdf("A synthetic document")
    read = vars(documents)["read_pages"]

    async def upload(engines: Mapping[Database, AsyncEngine]) -> None:
        intake = documents.Intake(engines, Fetcher())
        # Both have passed the "stored already?" check and kept their bytes before either goes on.
        both = asyncio.Barrier(2)

        async def together(kind: Kind, body: bytes) -> list[str]:
            await asyncio.wait_for(both.wait(), timeout=10)
            pages: list[str] = await read(kind, body)
            return pages

        monkeypatch.setattr(documents, "read_pages", together)
        first, second = await asyncio.gather(
            intake.upload(scene.case_id, data), intake.upload(scene.case_id, data)
        )
        assert first.event_id == second.event_id

    with_engines(migrated_server, "capture", upload)
    assert count(scene, "receipts") == 1
