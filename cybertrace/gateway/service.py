import asyncio
import logging
import time

from cybertrace.core.logging import LogEvent
from cybertrace.gateway.model import ModelServer
from cybertrace.gateway.queue import CallQueue
from cybertrace.gateway.schemas import GatewayError, GatewayStatus, ModelAnswer, ModelCall

logger = logging.getLogger(__name__)


class GatewayEvent(LogEvent):
    CALL_FINISHED = "gateway.call_finished"
    CALL_FAILED = "gateway.call_failed"


class Gateway:
    def __init__(
        self, queue: CallQueue, local: ModelServer, external: ModelServer | None = None
    ) -> None:
        self.queue = queue
        self.local = local
        self.external = external

    async def complete(self, call: ModelCall) -> ModelAnswer:
        """Wait for a slot and ask the model. Every way out of here frees the slot."""
        server = self.choose_server(call)
        started = time.monotonic()
        event = GatewayEvent.CALL_FAILED
        try:
            async with asyncio.timeout(call.timeout_seconds):
                async with self.queue.slot(call.priority):
                    text, complete = await server.complete(call)
            event = GatewayEvent.CALL_FINISHED
        except TimeoutError as error:
            raise GatewayError("TIMEOUT") from error
        finally:
            logger.info(event, extra={"duration_ms": round((time.monotonic() - started) * 1000)})
        return ModelAnswer(
            text=text, complete=complete, model_name=server.name, location=call.location
        )

    def choose_server(self, call: ModelCall) -> ModelServer:
        """Case text leaves this machine only for a simulated case of a tenant that allows it."""
        if call.location == "local":
            return self.local
        allowed = call.rules.workspace == "simulation" and call.rules.external_ai_allowed
        if not allowed or self.external is None:
            raise GatewayError("EXTERNAL_NOT_ALLOWED")
        return self.external

    async def status(self) -> GatewayStatus:
        queue = self.queue
        return GatewayStatus(
            in_flight=queue.running, waiting=len(queue.waiting), capacity=queue.capacity
        )
