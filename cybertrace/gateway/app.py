"""The gateway as one shared process, so its limits hold for all workers together."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from cybertrace.core.bodies import BodyTooLargeError, read_body
from cybertrace.core.config import GatewaySettings
from cybertrace.core.http import create_http_client
from cybertrace.gateway.model import ModelServer
from cybertrace.gateway.queue import CallQueue
from cybertrace.gateway.schemas import Failure, GatewayError, GatewayFailure, ModelAnswer, ModelCall
from cybertrace.gateway.service import Gateway

MAX_CALL_BYTES = 8_000_000
CLIENT_GONE = 499  # Nobody reads this answer.
STATUS: dict[Failure, int] = {
    "INVALID_CALL": 422,
    "EXTERNAL_NOT_ALLOWED": 403,
    "QUEUE_FULL": 429,
    "MODEL_REFUSED": 502,
    "MODEL_DOWN": 503,
    "GATEWAY_DOWN": 503,
    "TIMEOUT": 504,
}


def json_response(model: BaseModel, status: int = 200) -> Response:
    return Response(model.model_dump_json(), status, media_type="application/json")


async def disconnected(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def read_call(request: Request) -> ModelCall:
    """Only JSON is accepted. A web page cannot send that here without this server's consent."""
    if request.headers.get("content-type") != "application/json":
        raise GatewayError("INVALID_CALL")
    try:
        return ModelCall.model_validate_json(await read_body(request, MAX_CALL_BYTES))
    except (ValidationError, BodyTooLargeError) as error:
        raise GatewayError("INVALID_CALL") from error


async def calls(request: Request) -> Response:
    try:
        call = await read_call(request)
        answer = await complete_while_connected(request, call)
    except GatewayError as error:
        return json_response(GatewayFailure(code=error.code), STATUS[error.code])
    return json_response(answer) if answer else Response(status_code=CLIENT_GONE)


async def complete_while_connected(request: Request, call: ModelCall) -> ModelAnswer | None:
    """If the caller goes away, the model call is cancelled and its slot is free again."""
    gateway: Gateway = request.app.state.gateway
    answer = asyncio.create_task(gateway.complete(call))
    gone = asyncio.create_task(disconnected(request))
    try:
        await asyncio.wait([answer, gone], return_when=asyncio.FIRST_COMPLETED)
        return answer.result() if answer.done() else None
    finally:
        answer.cancel()
        gone.cancel()
        await asyncio.gather(answer, gone, return_exceptions=True)


async def status(request: Request) -> Response:
    gateway: Gateway = request.app.state.gateway
    return json_response(await gateway.status())


def create_app(settings: GatewaySettings) -> Starlette:
    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with create_http_client() as http:
            local = ModelServer(
                http, settings.model_url, settings.model_name, settings.model_api_key
            )
            external = None
            if settings.external_model_url and settings.external_model_name:
                external = ModelServer(
                    http,
                    settings.external_model_url,
                    settings.external_model_name,
                    settings.external_model_api_key,
                )
            queue = CallQueue(settings.model_calls_in_flight, settings.model_queue_size)
            app.state.gateway = Gateway(queue, local, external)
            yield

    routes = [Route("/v1/calls", calls, methods=["POST"]), Route("/v1/status", status)]
    return Starlette(routes=routes, lifespan=lifespan)
