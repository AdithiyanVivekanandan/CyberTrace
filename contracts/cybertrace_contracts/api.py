"""What the frontend receives besides ordinary responses: errors and live updates."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, JsonValue, RootModel

from cybertrace_contracts.base import Contract, Part, Ref
from cybertrace_contracts.names import (
    ConnectionState,
    DispatchStatus,
    EngagementMode,
    ErrorCode,
    JobStatus,
    ProposalStatus,
    ReviewState,
)


class ErrorDetail(Part):
    code: ErrorCode
    message: Annotated[str, Field(min_length=1, max_length=500)]
    details: dict[str, JsonValue]


class ErrorResponse(Part):
    """The body of every error. It has no schema_version, because its shape is fixed."""

    error: ErrorDetail


class MessageRef(Part):
    event_id: UUID
    thread_id: UUID | None


class JobState(Part):
    job_id: UUID
    status: JobStatus


class ObservationState(Part):
    observation_id: UUID
    review_state: ReviewState


class LinkState(Part):
    link_id: UUID
    revision: Annotated[int, Field(ge=1)]
    status: ReviewState


class ProposalState(Part):
    proposal_id: UUID
    status: ProposalStatus


class EngagementState(Part):
    engagement_id: UUID
    mode: EngagementMode
    epoch: Annotated[int, Field(ge=1)] | None = None


class DispatchState(Part):
    dispatch_id: UUID
    status: DispatchStatus


class ConnectionUpdate(Part):
    connection_id: UUID
    auth_state: ConnectionState


class ReportRef(Part):
    report_id: UUID


class AlertCode(Part):
    code: Ref


class Update(Contract):
    """Live updates carry IDs and states only. The client reads the rest over REST."""

    case_id: UUID
    seq: Annotated[int, Field(ge=1)]
    at: AwareDatetime


class MessageUpdate(Update):
    event_type: Literal["message.captured"]
    payload: MessageRef


class JobUpdate(Update):
    event_type: Literal["job.updated"]
    payload: JobState


class ObservationUpdate(Update):
    event_type: Literal["observation.created", "observation.reviewed"]
    payload: ObservationState


class LinkUpdate(Update):
    event_type: Literal["link.revised", "link.reviewed"]
    payload: LinkState


class ProposalUpdate(Update):
    event_type: Literal["proposal.held", "proposal.updated"]
    payload: ProposalState


class EngagementUpdate(Update):
    event_type: Literal["engagement.changed"]
    payload: EngagementState


class DispatchUpdate(Update):
    event_type: Literal["dispatch.updated"]
    payload: DispatchState


class ConnectionChanged(Update):
    event_type: Literal["connection.changed"]
    payload: ConnectionUpdate


class ReportReady(Update):
    event_type: Literal["report.ready"]
    payload: ReportRef


class Alert(Update):
    event_type: Literal["alert"]
    payload: AlertCode


class LiveUpdate(
    RootModel[
        Annotated[
            MessageUpdate
            | JobUpdate
            | ObservationUpdate
            | LinkUpdate
            | ProposalUpdate
            | EngagementUpdate
            | DispatchUpdate
            | ConnectionChanged
            | ReportReady
            | Alert,
            Field(discriminator="event_type"),
        ]
    ]
):
    """One live update. event_type decides the shape of payload."""
