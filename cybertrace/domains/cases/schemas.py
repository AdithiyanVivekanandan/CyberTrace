from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from cybertrace_contracts.names import FraudCategory
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, model_validator

from cybertrace.domains.fields import Command, Line, LongText

Workspace = Literal["live", "simulation"]
CaseRole = Literal["lead", "member", "viewer"]
LeadKind = Literal[
    "phone",
    "username",
    "handle",
    "profile_url",
    "url",
    "email",
    "upi_id",
    "account_ref",
    "prior_complaint",
    "prior_intelligence",
    "other",
]


class NewCase(Command):
    case_ref: Line
    title: Line
    category: FraudCategory = "undetermined"
    workspace: Workspace = "live"
    background: LongText | None = None


class Case(BaseModel):
    case_id: UUID
    case_ref: str
    title: str
    category: FraudCategory
    workspace: Workspace
    status: Literal["open", "closed"]
    background: str | None
    created_at: AwareDatetime
    my_role: CaseRole


class NewMember(Command):
    """Someone in the same tenant. Sending it again changes their role."""

    email: Annotated[str, Field(min_length=3, max_length=254)]
    role: CaseRole


class Member(BaseModel):
    user_id: UUID
    email: str
    display_name: str
    role: CaseRole


class NewLead(Command):
    kind: LeadKind
    value: Annotated[Line, Field(max_length=2_048)]
    platform: Line | None = None
    origin: Literal["complaint", "historical"] = "complaint"
    source_ref: Line | None = None
    notes: LongText | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.origin == "historical" and self.source_ref is None:
            raise ValueError("a historical lead needs a source_ref")
        return self


class Lead(BaseModel):
    lead_id: UUID
    kind: LeadKind
    value: str
    platform: str | None
    origin: Literal["complaint", "historical"]
    source_ref: str | None
    notes: str | None
    created_by: UUID
    created_at: AwareDatetime


def not_in_the_future(value: datetime) -> datetime:
    if value > datetime.now(UTC):
        raise ValueError("consent cannot be in the future")
    return value


class NewParticipant(Command):
    """A consenting test participant. consent_ref says where the consent is recorded."""

    label: Line
    consent_ref: Line
    consent_at: Annotated[AwareDatetime, AfterValidator(not_in_the_future)]


class Participant(BaseModel):
    participant_id: UUID
    label: str
    consent_ref: str
    consent_at: AwareDatetime
    revoked_at: AwareDatetime | None


class ConsentRevocation(Command):
    reason: LongText


class EndedEngagement(BaseModel):
    engagement_id: UUID
    mode: Literal["TERMINATED"]
    epoch: int


class RevokedConsent(BaseModel):
    participant_id: UUID
    ended_engagements: list[EndedEngagement]
