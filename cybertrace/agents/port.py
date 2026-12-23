"""The one way an agent is plugged in.

An agent is a function `(request, model) -> result`, where request and result are its contract in
`cybertrace_contracts`. It may be `async def` or `def`. It gets no database, secret or connection:
`model` is all it can use, and what the case allows is already fixed inside it.
"""

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import cast

from pydantic import BaseModel

from cybertrace.gateway.client import Checked, Completer, InvalidOutputError, ask
from cybertrace.gateway.schemas import CaseRules, Message, ModelCall, Priority

CALL_TIMEOUT_S = 60


class AgentModel:
    """The model gateway as one agent run sees it."""

    def __init__(self, gateway: Completer, rules: CaseRules, priority: Priority) -> None:
        self.gateway = gateway
        self.rules = rules
        self.priority: Priority = priority
        self.model_name: str | None = None
        self.repaired = False

    async def ask[Answer](
        self,
        messages: list[Message],
        schema: type[BaseModel],
        parse: Callable[[str], Answer],
        max_output_tokens: int = 2_000,
    ) -> Answer:
        """An answer that parse accepts. It gets one chance to correct what parse refuses."""
        call = ModelCall(
            priority=self.priority,
            rules=self.rules,
            messages=messages,
            json_schema=schema.model_json_schema(),
            timeout_seconds=CALL_TIMEOUT_S,
            max_output_tokens=max_output_tokens,
        )
        try:
            checked = await ask(self.gateway, call, parse)
        except InvalidOutputError as error:
            self.model_name = error.model_name
            raise
        self.model_name, self.repaired = checked.model_name, checked.repaired
        return checked.result


type AgentFunction[Request, Result] = Callable[[Request, AgentModel], Result | Awaitable[Result]]


@dataclass(frozen=True)
class Agent[Request: BaseModel, Result: BaseModel]:
    name: str  # As work.agent_runs knows it.
    version: str
    exchange: type[BaseModel]
    priority: Priority
    function: AgentFunction[Request, Result]

    @property
    def processor(self) -> str:
        """Who produced a result, as it is stored with the result."""
        return f"{self.name}:{self.version}"

    async def run(self, request: Request, gateway: Completer, rules: CaseRules) -> Checked[Result]:
        """Call the function and check its answer against the contract. Nothing is trusted."""
        model = AgentModel(gateway, rules, self.priority)
        if inspect.iscoroutinefunction(self.function):
            result = await self.function(request, model)
        else:
            # In a thread, so that a slow agent cannot stop the heartbeat.
            result = cast(Result, await asyncio.to_thread(self.function, request, model))
        checked = self.exchange.model_validate(
            {"request": request, "result": cast(Result, result).model_dump()}
        )
        return Checked(
            result=vars(checked)["result"],
            model_name=model.model_name or self.version,
            repaired=model.repaired,
        )
