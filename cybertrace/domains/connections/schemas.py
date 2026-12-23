import re
from typing import Annotated, Literal, Self
from uuid import UUID

from cybertrace_contracts.names import ConnectionState, Environment, Provider
from pydantic import AwareDatetime, BaseModel, Field, model_validator

from cybertrace.domains.fields import Command, Line

ORIGIN = re.compile(r"https?://[^/\s?#@]+")  # The only place the browser may then talk to.
ReceiveMode = Literal["webhook", "polling", "browser", "fixture", "upload"]
Operation = Literal[
    "receive", "send", "history", "attachments", "delivery_status", "read_status", "edit_events"
]
CapabilityState = Literal["SUPPORTED", "RESTRICTED", "UNSUPPORTED", "UNVERIFIED"]
MODES: dict[Provider, tuple[ReceiveMode, ...]] = {
    "telegram": ("webhook", "polling"),
    "whatsapp": ("webhook",),
    "messenger": ("webhook",),
    "instagram": ("webhook",),
    "x": ("webhook",),
    "website": ("browser",),
    "simulated": ("fixture", "webhook"),
    "upload": ("upload",),
}


class NewConnection(Command):
    """secret_ref is the name of a secret that the operator has stored, never the secret."""

    provider: Provider
    label: Line
    account_ref: Line
    receive_mode: ReceiveMode
    secret_ref: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")] | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.receive_mode not in MODES[self.provider]:
            raise ValueError(f"{self.provider} does not support this receive_mode")
        if self.provider == "website" and not ORIGIN.fullmatch(self.account_ref):
            raise ValueError("account_ref of a website is its origin, like https://shop.example")
        return self


class Capability(BaseModel):
    operation: Operation
    state: CapabilityState


class Connection(BaseModel):
    """verified_live_at is set only by a recorded round trip with the real platform."""

    connection_id: UUID
    provider: Provider
    label: str
    account_ref: str
    environment: Environment
    receive_mode: ReceiveMode
    auth_state: ConnectionState
    verified_live_at: AwareDatetime | None
    last_inbound_at: AwareDatetime | None
    last_outbound_at: AwareDatetime | None
    capabilities: list[Capability]


class Check(BaseModel):
    """One recorded check of a connection. detail is a code such as NO_ROUND_TRIP."""

    kind: Literal["identity", "receive", "send", "round_trip"]
    result: Literal["pass", "fail"]
    detail: str | None
    run_at: AwareDatetime


class ConnectionDetail(Connection):
    """checks holds the newest first, so it says why a connection is not working yet."""

    checks: list[Check]
