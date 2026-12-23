"""How a worker asks the model: a client for the gateway process, and `ask` for checked answers."""

from collections.abc import Callable
from typing import Protocol, Self

import httpx
from pydantic import BaseModel, ValidationError

from cybertrace.core.http import create_http_client
from cybertrace.gateway.schemas import (
    GatewayError,
    GatewayFailure,
    GatewayStatus,
    Message,
    ModelAnswer,
    ModelCall,
)

ANSWER_MARGIN = 5  # The gateway reports a timeout itself. This is only for when it hangs.
MAX_PROBLEMS = 10


class Completer(Protocol):
    async def complete(self, call: ModelCall) -> ModelAnswer: ...


class GatewayClient:
    def __init__(self, url: str) -> None:
        self.http = create_http_client()
        self.url = url.rstrip("/")

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.http.aclose()

    async def complete(self, call: ModelCall) -> ModelAnswer:
        body = call.model_dump_json().encode()
        answer = await self.request("POST", "/v1/calls", call.timeout_seconds + ANSWER_MARGIN, body)
        return ModelAnswer.model_validate_json(answer)

    async def status(self) -> GatewayStatus:
        return GatewayStatus.model_validate_json(await self.request("GET", "/v1/status", 5))

    async def request(self, method: str, path: str, timeout: float, body: bytes = b"") -> bytes:
        headers = {"Content-Type": "application/json"}
        try:
            response = await self.http.request(
                method, self.url + path, content=body, headers=headers, timeout=timeout
            )
        except httpx.HTTPError as error:
            raise GatewayError("GATEWAY_DOWN") from error
        if response.status_code == 200:
            return response.content
        try:
            failure = GatewayFailure.model_validate_json(response.content)
        except ValidationError as error:
            raise GatewayError("GATEWAY_DOWN") from error
        raise GatewayError(failure.code)


class InvalidOutputError(Exception):
    """The model's answer was wrong, and so was its correction. Nothing of it may be stored."""

    def __init__(self, model_name: str) -> None:
        super().__init__("INVALID_OUTPUT")
        self.model_name = model_name


class Checked[Result](BaseModel):
    result: Result
    model_name: str
    repaired: bool


def describe(error: ValueError) -> str:
    """What was wrong, for the model. It may quote the model's own answer, so it is never logged."""
    if not isinstance(error, ValidationError):
        return str(error)[:500]
    problems = error.errors(include_url=False, include_input=False)[:MAX_PROBLEMS]
    return "; ".join(f"{'.'.join(map(str, p['loc'])) or 'answer'}: {p['msg']}" for p in problems)


async def ask[Result](
    model: Completer, call: ModelCall, parse: Callable[[str], Result]
) -> Checked[Result]:
    """Ask the model, and once more if parse refuses the answer. parse raises ValueError for that.

    A ValidationError is a ValueError, so parse can be Model.model_validate_json or do more checks.
    """
    for repaired in (False, True):
        answer = await model.complete(call)
        try:
            if not answer.complete:
                raise ValueError("the answer was cut off; write a shorter one")
            result = parse(answer.text)
        except ValueError as error:
            request = f"This was refused: {describe(error)}. Send the whole corrected JSON only."
            wrong = Message(role="assistant", content=answer.text[:20_000])
            messages = [*call.messages[:18], wrong, Message(role="user", content=request)]
            call = call.model_copy(update={"messages": messages})
        else:
            return Checked(result=result, model_name=answer.model_name, repaired=repaired)
    raise InvalidOutputError(answer.model_name)
