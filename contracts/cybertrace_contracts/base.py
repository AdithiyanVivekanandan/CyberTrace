"""The shared settings and field types of every contract."""

import hashlib
from collections.abc import Iterable
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from cybertrace_contracts.text_rules import no_identity_claim, safe_draft

SCHEMA_VERSION = "1"


class Part(BaseModel):
    """A piece of a contract. Unknown fields are errors, and errors never repeat the input."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class Contract(Part):
    schema_version: Literal["1"]


def unique(ids: list[UUID]) -> list[UUID]:
    if len(set(ids)) != len(ids):
        raise ValueError("the same ID is listed twice")
    return ids


Ref = Annotated[str, Field(min_length=1, max_length=200)]
MessageText = Annotated[str, Field(max_length=20_000)]
LongText = Annotated[str, Field(max_length=1_000_000)]
Value = Annotated[str, Field(min_length=1, max_length=2_000)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Url = Annotated[str, Field(pattern=r"^https?://\S+$", max_length=2048)]
Offset = Annotated[int, Field(ge=0, description="Counted in Unicode code points")]
PageNumber = Annotated[int, Field(ge=1, le=10_000)]
Ids = Annotated[list[UUID], Field(max_length=200), AfterValidator(unique)]
SomeIds = Annotated[Ids, Field(min_length=1)]
Finding = Annotated[str, Field(min_length=1, max_length=2_000), AfterValidator(no_identity_claim)]
Draft = Annotated[str, Field(min_length=1, max_length=1_000), AfterValidator(safe_draft)]


def check_digest(text: str, digest: str) -> None:
    if hashlib.sha256(text.encode()).hexdigest() != digest:
        raise ValueError("text_sha256 is not the digest of the text")


def check_cited(cited: Iterable[UUID], supplied: Iterable[UUID]) -> None:
    """Every ID in a result must come from its request."""
    if not set(cited) <= set(supplied):
        raise ValueError("cites an ID that was not supplied")


def check_span(text: str, start: int, end: int, expected: str) -> None:
    # Python shortens a slice that ends beyond the text, so check the end first.
    if not start < end <= len(text) or text[start:end] != expected:
        raise ValueError("the span does not match the text")
