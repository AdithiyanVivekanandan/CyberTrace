from typing import Annotated, Literal
from uuid import UUID

from cybertrace_contracts.names import DispatchStatus
from pydantic import AwareDatetime, BaseModel, Field

from cybertrace.domains.fields import Command, LongText


class ManualReply(Command):
    """expected_epoch is the epoch the user was looking at. If it changed, the answer is 409."""

    text: Annotated[LongText, Field(max_length=4_000)]  # Telegram takes no more.
    expected_epoch: Annotated[int, Field(ge=1, le=2_147_483_647)]


class Reconciliation(Command):
    """What the investigator found out about a send with no answer. note says how."""

    outcome: Literal["accepted", "failed"]
    note: LongText


class Dispatch(BaseModel):
    """One message on its way out. reconcile_note also says why one waits or was canceled."""

    dispatch_id: UUID
    thread_id: UUID
    kind: Literal["chat_message", "web_form", "web_chat"]
    origin: Literal["ai", "investigator"]
    status: DispatchStatus
    content_text: str
    reconcile_note: str | None
    created_at: AwareDatetime
