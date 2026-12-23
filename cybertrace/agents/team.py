"""One slot for every agent. A stand-in fills each slot until a member's function replaces it.

To plug in a function, name it in the setting CYBERTRACE_AGENTS, for example
{"extraction": "member3.extraction:run"}. Its module must define VERSION.
See docs/AGENT_INTEGRATION.md.
"""

import importlib
from collections.abc import Mapping
from dataclasses import dataclass, fields

from cybertrace_contracts.agents import (
    CollectionExchange,
    CollectionRequest,
    CommunicationExchange,
    CommunicationRequest,
    CommunicationResult,
    ConversationExchange,
    ConversationRequest,
    ConversationResult,
    DocumentExchange,
    DocumentRequest,
    DocumentResult,
    ExtractionExchange,
    ExtractionRequest,
    IntelligenceExchange,
    IntelligenceRequest,
    IntelligenceResult,
    MentionsResult,
    NavigatorExchange,
    NavigatorRequest,
    NavigatorResult,
    ProfilingExchange,
    ProfilingRequest,
    ProfilingResult,
)
from pydantic import BaseModel

from cybertrace.agents import conversation, rules
from cybertrace.agents.port import Agent, AgentFunction
from cybertrace.gateway.schemas import Priority

STAND_IN_VERSION = "stand-in-1"


class UnknownAgentError(ValueError):
    pass


@dataclass(frozen=True)
class Team:
    """The field names are the agent names that work.agent_runs accepts."""

    conversation: Agent[ConversationRequest, ConversationResult]
    extraction: Agent[ExtractionRequest, MentionsResult]
    communication_analysis: Agent[CommunicationRequest, CommunicationResult]
    document_analysis: Agent[DocumentRequest, DocumentResult]
    collection: Agent[CollectionRequest, MentionsResult]
    intelligence: Agent[IntelligenceRequest, IntelligenceResult]
    profiling: Agent[ProfilingRequest, ProfilingResult]
    browser_navigator: Agent[NavigatorRequest, NavigatorResult]


def build_team(plugged: Mapping[str, str] | None = None) -> Team:
    """plugged maps an agent name to "module:function". The rest keep their stand-ins."""
    plugged = plugged or {}
    if unknown := set(plugged) - {field.name for field in fields(Team)}:
        raise UnknownAgentError(f"no agent is called {', '.join(sorted(unknown))}")

    def slot[Request: BaseModel, Result: BaseModel](
        name: str,
        exchange: type[BaseModel],
        priority: Priority,
        stand_in: AgentFunction[Request, Result],
    ) -> Agent[Request, Result]:
        if target := plugged.get(name):
            module_name, _, function_name = target.partition(":")
            module = importlib.import_module(module_name)
            function = getattr(module, function_name)
            return Agent(name, module.VERSION, exchange, priority, function)
        return Agent(name, STAND_IN_VERSION, exchange, priority, stand_in)

    return Team(
        conversation=slot(
            "conversation", ConversationExchange, "conversation", conversation.converse
        ),
        extraction=slot("extraction", ExtractionExchange, "extraction", rules.extract),
        communication_analysis=slot(
            "communication_analysis", CommunicationExchange, "extraction", rules.analyse
        ),
        document_analysis=slot(
            "document_analysis", DocumentExchange, "extraction", rules.analyse_document
        ),
        collection=slot("collection", CollectionExchange, "extraction", rules.collect),
        intelligence=slot("intelligence", IntelligenceExchange, "correlation", rules.correlate),
        profiling=slot("profiling", ProfilingExchange, "report", rules.profile),
        browser_navigator=slot(
            "browser_navigator", NavigatorExchange, "conversation", rules.navigate
        ),
    )
