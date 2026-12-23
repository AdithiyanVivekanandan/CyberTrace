from typing import Annotated, Literal, Self
from uuid import UUID

from cybertrace_contracts.agents import Assertion
from cybertrace_contracts.base import Sha256
from cybertrace_contracts.names import (
    ClaimType,
    Environment,
    ObservationType,
    Polarity,
    ReviewState,
    SourceKind,
    SpeakerRole,
)
from pydantic import AwareDatetime, BaseModel, Field, model_validator

from cybertrace.core.paging import PageRequest
from cybertrace.domains.fields import Command, Line, LongText

Category = Literal[
    "investment_trading",
    "recruitment",
    "task_based",
    "ecommerce",
    "customer_care_impersonation",
    "loan_financial",
    "other_financial",
    "undetermined",
]
TargetKind = Literal["case", "observation", "link", "assessment", "profile"]
Revision = Annotated[int, Field(ge=1, le=2_147_483_647)]


class Observation(BaseModel):
    """One finding. supersedes_id names the finding that this one corrects."""

    observation_id: UUID
    review_state: ReviewState
    obs_type: ObservationType
    raw_value: str
    normalized_value: str | None
    claim_type: ClaimType
    polarity: Polarity
    speaker_role: SpeakerRole
    account_id: UUID | None
    environment: Environment
    origin: Literal["extracted", "historical", "investigator"]
    supersedes_id: UUID | None
    source_deleted_at: AwareDatetime | None


class ObservationFilter(PageRequest):
    review_state: ReviewState | None = None


class Span(BaseModel):
    """Where a finding was read. start and end count Unicode code points of the event's text."""

    event_id: UUID
    event_revision: int
    text_sha256: Sha256
    source_kind: SourceKind
    page: int | None
    start: int
    end: int
    excerpt: str


class Match(BaseModel):
    """The same or a similar value in another case. A lead, never a statement of identity."""

    other_case_id: UUID
    other_case_ref: str
    other_observation_id: UUID
    obs_type: ObservationType
    normalized_value: str
    strength: Literal["exact", "weak"]


class Link(BaseModel):
    link_id: UUID
    status: ReviewState
    revision: int
    account_a: UUID
    account_b: UUID
    relation_type: str
    strength: Literal["exact", "contextual", "weak"]
    explanation: str | None
    observation_ids: list[UUID]


class Assessment(BaseModel):
    assessment_id: UUID
    review_state: ReviewState
    account_id: UUID | None
    category: Category
    rationale: str
    observation_ids: list[UUID]


class Profile(BaseModel):
    account_id: UUID
    version: int
    review_state: ReviewState
    stale: bool
    assertions: list[Assertion]


class Correction(Command):
    """What the finding should have said. Whatever is left out stays as it was."""

    raw_value: Line
    obs_type: ObservationType | None = None
    claim_type: ClaimType | None = None
    polarity: Polarity | None = None
    speaker_role: SpeakerRole | None = None


class ObservationReview(Command):
    """expected_state is the state the reviewer saw. corrected goes with correct, and only then."""

    decision: Literal["accept", "reject", "defer", "correct"]
    expected_state: ReviewState
    rationale: LongText | None = None
    corrected: Correction | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if (self.decision == "correct") != (self.corrected is not None):
            raise ValueError("corrected goes with the decision correct")
        return self


class LinkReview(Command):
    decision: Literal["accept", "reject", "defer"]
    revision: Revision
    expected_status: ReviewState
    rationale: LongText


class NewRemark(Command):
    target_kind: TargetKind
    target_id: UUID
    body: LongText
    is_follow_up: bool = False


class Remark(BaseModel):
    remark_id: UUID
    target_kind: TargetKind
    target_id: UUID
    body: str
    is_follow_up: bool
    at: AwareDatetime
    author_id: UUID


class RemarkFilter(PageRequest):
    target_id: UUID | None = None
