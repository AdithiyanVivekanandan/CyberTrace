from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from cybertrace_contracts.names import EngagementMode
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field

from cybertrace.domains.fields import Command, Line, LongText

MAX_DURATION = timedelta(days=90)
AllowedAction = Literal["auto_reply", "ask_questions", "web_enquiry", "web_chat"]
EngagementCommandName = Literal["approve", "pause", "resume", "takeover", "terminate"]


def soon(value: datetime) -> datetime:
    now = datetime.now(UTC)
    if not now < value <= now + MAX_DURATION:
        raise ValueError(f"must be in the next {MAX_DURATION.days} days")
    return value


def unique(actions: list[AllowedAction]) -> list[AllowedAction]:
    if len(set(actions)) != len(actions):
        raise ValueError("an action is listed twice")
    return actions


class NewEngagement(Command):
    """The scope cannot be edited later. A wider scope is a new engagement with a new approval."""

    participant_id: UUID
    connection_id: UUID
    objective: LongText
    test_persona: LongText | None = None
    collect_allowed: bool = True
    reply_allowed: bool = False
    allowed_actions: Annotated[list[AllowedAction], AfterValidator(unique)] = Field(
        default_factory=list
    )
    max_sends_per_hour: Annotated[int, Field(ge=0, le=120)] = 20
    expires_at: Annotated[AwareDatetime, AfterValidator(soon)]


class Engagement(BaseModel):
    engagement_id: UUID
    participant_id: UUID
    connection_id: UUID
    objective: str
    test_persona: str | None
    collect_allowed: bool
    reply_allowed: bool
    allowed_actions: list[AllowedAction]
    max_sends_per_hour: int
    mode: EngagementMode
    epoch: int
    expires_at: AwareDatetime
    approved_by: UUID | None
    approved_at: AwareDatetime | None


class EngagementCommand(Command):
    """expected_epoch is the epoch the user was looking at. If it changed, the answer is 409."""

    command: EngagementCommandName
    expected_epoch: Annotated[int, Field(ge=1, le=2_147_483_647)]
    reason: LongText | None = None


class EngagementStatus(BaseModel):
    engagement_id: UUID
    mode: EngagementMode
    epoch: int


class NewRoute(Command):
    """Ties one conversation on the connection to this engagement."""

    provider_thread_ref: Line


class Route(BaseModel):
    route_id: UUID
    engagement_id: UUID
    connection_id: UUID
    provider_thread_ref: str
    status: Literal["active", "revoked"]
