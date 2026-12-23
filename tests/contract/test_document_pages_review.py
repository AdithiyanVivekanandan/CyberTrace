"""A document source must resolve to one physical page."""

import hashlib
from uuid import UUID

import pytest
from cybertrace_contracts.agents import DocumentRequest
from pydantic import ValidationError


def test_two_distinct_pages_cannot_claim_the_same_source_offsets() -> None:
    text = "Page one\fPage two"
    with pytest.raises(ValidationError):
        DocumentRequest.model_validate(
            {
                "schema_version": "1",
                "environment": "simulated",
                "event_id": UUID(int=1),
                "event_revision": 1,
                "text": text,
                "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "pages": [
                    {"page": 1, "start": 0, "end": 8},
                    {"page": 2, "start": 0, "end": len(text)},
                ],
            }
        )
