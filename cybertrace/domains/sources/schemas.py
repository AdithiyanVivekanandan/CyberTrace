from typing import Literal
from uuid import UUID

from cybertrace_contracts.base import Url
from pydantic import AwareDatetime, BaseModel, ConfigDict


class NewSource(BaseModel):
    """One page. Nothing here follows the links of a page to read a whole site."""

    model_config = ConfigDict(extra="forbid")

    url: Url
    scope: Literal["page"] = "page"


class Source(BaseModel):
    source_id: UUID
    url: str | None
    source_ref: str | None
    scope: Literal["page", "site"]
    requested_by: UUID
    requested_at: AwareDatetime
    approved_at: AwareDatetime | None
    revoked_at: AwareDatetime | None
