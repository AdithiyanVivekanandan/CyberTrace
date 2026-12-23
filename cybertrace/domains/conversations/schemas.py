from typing import Annotated, Literal
from uuid import UUID

from cybertrace_contracts.base import Sha256
from cybertrace_contracts.names import DispatchStatus, Environment, ProposalStatus
from pydantic import AwareDatetime, BaseModel, Field

from cybertrace.core.paging import PageRequest
from cybertrace.domains.fields import Command, LongText


class Thread(BaseModel):
    thread_id: UUID
    status: Literal["ACTIVE", "PAUSED", "COMPLETED", "FAILED"]
    engagement_id: UUID
    connection_id: UUID
    environment: Environment
    timeline_version: int
    automation_hold: bool
    hold_reason: str | None


class Turn(BaseModel):
    """One version of one message. supersedes_turn_id names the version it replaces.

    dispatch_status is set on our own messages. text is null for a deletion, and if the stored
    text failed its integrity check.
    """

    turn_id: UUID
    seq: int
    event_id: UUID
    event_kind: str
    event_revision: int
    direction: Literal["inbound", "outbound"]
    origin: Literal["participant", "bot", "investigator", "simulation"]
    text: str | None
    supersedes_turn_id: UUID | None
    captured_at: AwareDatetime
    dispatch_status: DispatchStatus | None
    integrity_ok: bool


class Proposal(BaseModel):
    """reasons says why it is held or blocked. Send draft_sha256 and epoch back to review it."""

    proposal_id: UUID
    status: ProposalStatus
    thread_id: UUID
    action: Literal["draft", "wait", "escalate", "propose_close"]
    reason_code: str
    draft_text: str | None
    draft_sha256: Sha256 | None
    reasons: list[str]
    epoch: int
    expires_at: AwareDatetime
    created_at: AwareDatetime


class ProposalFilter(PageRequest):
    status: ProposalStatus | None = None


class ProposalReview(Command):
    """The epoch and draft digest that the reviewer saw. draft_sha256 is null without a draft."""

    decision: Literal["approve", "reject"]
    expected_epoch: Annotated[int, Field(ge=1, le=2_147_483_647)]
    draft_sha256: Sha256 | None = None
    rationale: LongText | None = None
