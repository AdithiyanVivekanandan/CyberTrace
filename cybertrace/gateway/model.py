"""Talks to an OpenAI-compatible server, such as Ollama or vLLM."""

from typing import Annotated

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from cybertrace.gateway.schemas import GatewayError, ModelCall

MAX_ANSWER_BYTES = 4_000_000


class ServerMessage(BaseModel):
    content: str | None = None


class Choice(BaseModel):
    message: ServerMessage
    finish_reason: str | None = None


class Completion(BaseModel):
    choices: Annotated[list[Choice], Field(min_length=1)]


def create_http_client() -> httpx.AsyncClient:
    """Ignores proxy variables and redirects, so case text goes only to the configured address."""
    return httpx.AsyncClient(trust_env=False, follow_redirects=False)


class ModelServer:
    def __init__(
        self, http: httpx.AsyncClient, url: str, name: str, api_key: SecretStr | None
    ) -> None:
        self.http = http
        self.url = f"{url.rstrip('/')}/chat/completions"
        self.name = name
        self.headers = {"Authorization": f"Bearer {api_key.get_secret_value()}"} if api_key else {}

    async def complete(self, call: ModelCall) -> tuple[str, bool]:
        """Return the text and whether it is complete. The caller sets the time limit."""
        body = {
            "model": self.name,
            "messages": [message.model_dump() for message in call.messages],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": call.json_schema, "strict": True},
            },
            "temperature": 0,
            "presence_penalty": 0,  # Qwen's default makes it leave out values that repeat.
            "max_tokens": call.max_output_tokens,
            "reasoning_effort": "none",
        }
        try:
            choice = parse(await self.post(body, call.timeout_seconds)).choices[0]
        except httpx.HTTPError as error:
            raise GatewayError("MODEL_DOWN") from error
        return choice.message.content or "", choice.finish_reason == "stop"

    async def post(self, body: object, timeout: float) -> bytes:
        answer = bytearray()
        # The caller's own limit ends the call first. These catch a server that is not there.
        limits = httpx.Timeout(timeout + 5, connect=5)
        async with self.http.stream(
            "POST", self.url, json=body, headers=self.headers, timeout=limits
        ) as response:
            if response.status_code >= 500 or response.status_code == 429:
                raise GatewayError("MODEL_DOWN")
            if response.status_code != 200:
                raise GatewayError("MODEL_REFUSED")
            async for chunk in response.aiter_bytes():
                answer += chunk
                if len(answer) > MAX_ANSWER_BYTES:
                    raise GatewayError("MODEL_DOWN")
        return bytes(answer)


def parse(answer: bytes) -> Completion:
    try:
        return Completion.model_validate_json(answer)
    except ValidationError as error:
        raise GatewayError("MODEL_DOWN") from error
