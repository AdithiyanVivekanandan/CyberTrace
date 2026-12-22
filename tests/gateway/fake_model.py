"""A model server that behaves badly on demand. It speaks the same protocol as Ollama and vLLM."""

import asyncio
import json
from dataclasses import dataclass, field

from pydantic import JsonValue
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route


@dataclass
class FakeModel:
    """Each request takes the next reply; the last one repeats. "hang" never answers."""

    replies: list[str] = field(default_factory=lambda: ['{"value": 1}'])
    requests: list[dict[str, JsonValue]] = field(default_factory=list)
    headers: list[dict[str, str]] = field(default_factory=list)
    running: int = 0
    most_running: int = 0
    cancelled: int = 0

    def app(self) -> Starlette:
        return Starlette(routes=[Route("/v1/chat/completions", self.complete, methods=["POST"])])

    async def complete(self, request: Request) -> Response:
        self.requests.append(json.loads(await request.body()))
        self.headers.append(dict(request.headers))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        try:
            if reply == "hang":
                while not await request.is_disconnected():
                    await asyncio.sleep(0.01)
                self.cancelled += 1
            return self.respond(reply)
        finally:
            self.running -= 1

    @staticmethod
    def respond(reply: str) -> Response:
        if reply.startswith("status "):
            return Response(
                "planted-secret", int(reply.split()[1]), {"Location": "http://x.example"}
            )
        if reply == "garbage":
            return Response("<html>not json")
        if reply == "huge":
            return Response(b" " * 4_100_000)
        if reply == "no choices":
            return Response('{"choices": []}')
        cut = reply.startswith("cut ")
        choice = {
            "message": {"role": "assistant", "content": reply.removeprefix("cut ")},
            "finish_reason": "length" if cut else "stop",
        }
        return Response(json.dumps({"choices": [choice]}))
