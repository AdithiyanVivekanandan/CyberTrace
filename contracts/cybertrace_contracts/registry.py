"""Every contract by name, with its fixtures and exported JSON Schema."""

import json
from pathlib import Path
from typing import TypedDict

from pydantic import BaseModel, JsonValue, TypeAdapter

from cybertrace_contracts import agents, api, events

FOLDER = Path(__file__).parent
CONTRACTS: dict[str, type[BaseModel]] = {
    "normalized_event": events.NormalizedEvent,
    "evidence_reference": events.EvidenceReference,
    "document_upload": events.DocumentUpload,
    "error_response": api.ErrorResponse,
    "live_update": api.LiveUpdate,
    "conversation": agents.ConversationExchange,
    "extraction": agents.ExtractionExchange,
    "document_analysis": agents.DocumentExchange,
    "collection": agents.CollectionExchange,
    "communication_analysis": agents.CommunicationExchange,
    "intelligence": agents.IntelligenceExchange,
    "profiling": agents.ProfilingExchange,
    "browser_navigator": agents.NavigatorExchange,
}


class ValidExample(TypedDict):
    name: str
    data: JsonValue


class InvalidExample(TypedDict):
    name: str
    reason: str
    data: JsonValue


class Fixtures(TypedDict):
    environment: str
    valid: list[ValidExample]
    invalid: list[InvalidExample]


def load_fixtures(name: str) -> Fixtures:
    text = (FOLDER / "fixtures" / f"{name}.json").read_text(encoding="utf-8")
    return TypeAdapter(Fixtures).validate_json(text)


def schema_text(name: str) -> str:
    schema = CONTRACTS[name].model_json_schema()
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def schema_path(name: str) -> Path:
    return FOLDER / "schemas" / f"{name}.json"
