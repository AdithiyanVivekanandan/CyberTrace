"""A retried upload should finish the original evidence record after a parser interruption."""

from asyncio import CancelledError
from collections.abc import Mapping

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from cybertrace.capture import documents, parsing
from cybertrace.capture.fetch import Fetcher
from cybertrace.db.logins import Database
from tests.conftest import PostgresServer
from tests.integration.evidence import with_engines
from tests.integration.intake.test_uploads import count, live_scene
from tests.unit.pdfs import pdf


def test_a_retry_uses_the_original_receipt_after_parser_interruption(
    migrated_server: PostgresServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene = live_scene(migrated_server)
    read = parsing.read_pages
    data = pdf("A synthetic document")

    async def interrupted(*_: object) -> list[str]:
        raise CancelledError

    async def upload(engines: Mapping[Database, AsyncEngine]) -> None:
        intake = documents.Intake(engines, Fetcher())
        with monkeypatch.context() as patches:
            patches.setattr(documents, "read_pages", interrupted)
            with pytest.raises(CancelledError):
                await intake.upload(scene.case_id, data)
        assert vars(documents)["read_pages"] is read
        assert count(scene, "receipts") == 1
        await intake.upload(scene.case_id, data)

    with_engines(migrated_server, "capture", upload)
    assert count(scene, "receipts") == 1
