from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

Priority = Literal["conversation", "extraction", "correlation", "report"]
Location = Literal["local", "external_approved"]
Failure = Literal[
    "QUEUE_FULL",
    "TIMEOUT",
    "MODEL_DOWN",
    "MODEL_REFUSED",
    "EXTERNAL_NOT_ALLOWED",
    "GATEWAY_DOWN",
    "INVALID_CALL",
]


class GatewayPart(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Message(GatewayPart):
    role: Literal["system", "user", "assistant"]
    content: Annotated[str, Field(max_length=200_000)]


class CaseRules(GatewayPart):
    """What the case allows. The caller reads both values from the database, never from an agent."""

    workspace: Literal["live", "simulation"]
    external_ai_allowed: bool


class ModelCall(GatewayPart):
    """timeout_seconds covers everything: waiting in the queue and the answer itself."""

    priority: Priority
    rules: CaseRules
    messages: Annotated[list[Message], Field(min_length=1, max_length=20)]
    json_schema: dict[str, JsonValue]
    location: Location = "local"
    timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 60
    max_output_tokens: Annotated[int, Field(ge=1, le=16_000)] = 2_000


class ModelAnswer(GatewayPart):
    """What the model wrote. It is untrusted until the caller has checked it."""

    text: str
    complete: bool
    model_name: str
    location: Location


class GatewayStatus(GatewayPart):
    in_flight: int
    waiting: int
    capacity: int


class GatewayFailure(GatewayPart):
    code: Failure


class GatewayError(Exception):
    """A model call that gave no answer. The code is safe to store and log."""

    def __init__(self, code: Failure) -> None:
        super().__init__(code)
        self.code = code
