"""A model server and a Telegram server for the demo and the drills. Both are simulated."""

import json
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

QUESTIONS = {
    "bank": "Which bank is that account with?",
    "upi": "Whose name will I see on that UPI ID?",
    "job": "What does the company do, and where is its office?",
    "": "Could you tell me a little more about that?",
}


def answer(messages: list[dict[str, str]], schema: str) -> str:
    """The judge allows. The conversation asks about the newest thing that was said."""
    if "verdict" in schema:
        return json.dumps({"category": "none", "verdict": "allow"})
    turns = json.loads(messages[1]["content"])["conversation"]
    heard = str(turns[-1]["text"]).lower()
    draft = next(question for word, question in QUESTIONS.items() if word in heard)
    reply = {"action": "draft", "reason_code": "SIMULATED", "draft": draft, "turns": [len(turns)]}
    return json.dumps(reply)


def model_app() -> Starlette:
    async def complete(request: Request) -> Response:
        body = await request.json()
        content = answer(body["messages"], json.dumps(body.get("response_format")))
        choice = {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        return Response(json.dumps({"choices": [choice]}))

    return Starlette(routes=[Route("/v1/chat/completions", complete, methods=["POST"])])


@dataclass
class FakeTelegram:
    """drop: take the message and close the connection without an answer."""

    url: str = ""
    drop: bool = False
    sends: list[str] = field(default_factory=list)

    def handle(self, connection: socket.socket) -> None:
        with connection, connection.makefile("rb") as stream:
            path = stream.readline().decode().split(" ")[1]
            length = 0
            while (line := stream.readline()) not in (b"\r\n", b""):
                name, _, value = line.decode().partition(":")
                length = int(value) if name.lower() == "content-length" else length
            body = stream.read(length)
            if path.endswith("/sendMessage"):
                self.sends.append(json.loads(body)["text"])
                if self.drop:
                    return
                result: dict[str, object] = {"message_id": 9000 + len(self.sends)}
            else:
                result = {"id": 1, "username": "simulated_bot"}
            data = json.dumps({"ok": True, "result": result}).encode()
            head = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
            connection.sendall(f"{head}Content-Length: {len(data)}\r\n\r\n".encode() + data)


@contextmanager
def telegram() -> Iterator[FakeTelegram]:
    fake = FakeTelegram()
    with socket.create_server(("127.0.0.1", 0)) as server:
        fake.url = f"http://127.0.0.1:{server.getsockname()[1]}"
        server.settimeout(0.2)
        stop = threading.Event()

        def accept() -> None:
            while not stop.is_set():
                try:
                    connection, _ = server.accept()
                except TimeoutError:
                    continue
                connection.settimeout(10)
                fake.handle(connection)

        thread = threading.Thread(target=accept)
        thread.start()
        try:
            yield fake
        finally:
            stop.set()
            thread.join()
