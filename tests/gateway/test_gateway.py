"""The real gateway server and client, against a fake model on another port."""

import asyncio
import io
import json
import logging
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass

import httpx
import pytest
from pydantic import BaseModel, SecretStr

from cybertrace.core.config import GatewaySettings, SettingsError
from cybertrace.core.logging import configure_logging
from cybertrace.gateway.app import STATUS, create_app
from cybertrace.gateway.client import GatewayClient, InvalidOutputError, ask
from cybertrace.gateway.schemas import CaseRules, Failure, GatewayError, Message, ModelCall
from tests.gateway.fake_model import FakeModel
from tests.serving import serve

LIVE = CaseRules(workspace="live", external_ai_allowed=True)
SIMULATED = CaseRules(workspace="simulation", external_ai_allowed=True)
TEXT = "planted-message-text கடை"


class Answer(BaseModel):
    value: int


def call(**changes: object) -> ModelCall:
    values: dict[str, object] = {
        "priority": "extraction",
        "rules": LIVE,
        "messages": [Message(role="user", content=TEXT)],
        "json_schema": Answer.model_json_schema(),
        "timeout_seconds": 20,
    }
    return ModelCall.model_validate(values | changes)


@dataclass
class Setup:
    url: str
    local: FakeModel
    external: FakeModel

    def run[Result](self, work: Callable[[GatewayClient], Awaitable[Result]]) -> Result:
        async def with_client() -> Result:
            async with GatewayClient(self.url) as client:
                return await asyncio.wait_for(work(client), timeout=30)

        return asyncio.run(with_client())


@pytest.fixture
def gateway() -> Iterator[Setup]:
    local, external = FakeModel(), FakeModel()
    with serve(local.app()) as local_url, serve(external.app()) as external_url:
        settings = GatewaySettings(
            model_url=local_url + "/v1",
            model_name="qwen-test",
            model_calls_in_flight=2,
            model_queue_size=2,
            external_model_url=external_url + "/v1",
            external_model_name="external-test",
            external_model_api_key=SecretStr("fake-key"),
        )
        with serve(create_app(settings)) as url:
            yield Setup(url, local, external)


async def until_idle(client: GatewayClient) -> None:
    while (status := await client.status()).in_flight or status.waiting:
        await asyncio.sleep(0.01)


async def until(condition: Callable[[], bool]) -> None:
    while not condition():
        await asyncio.sleep(0.01)


def test_a_good_answer_is_checked_and_returned(gateway: Setup) -> None:
    checked = gateway.run(lambda client: ask(client, call(), Answer.model_validate_json))
    assert (checked.result, checked.model_name, checked.repaired) == (
        Answer(value=1),
        "qwen-test",
        False,
    )
    [sent] = gateway.local.requests
    assert sent["messages"] == [{"role": "user", "content": TEXT}]
    assert (sent["model"], sent["reasoning_effort"], sent["temperature"]) == (
        "qwen-test",
        "none",
        0,
    )
    assert sent["presence_penalty"] == 0
    assert sent["response_format"]["json_schema"]["schema"] == Answer.model_json_schema()  # type: ignore[index, call-overload]


@pytest.mark.parametrize("bad", ["not json", '{"value": "x"}', "", 'cut {"value": 1}', "[" * 9_000])
def test_a_wrong_answer_gets_one_repair(gateway: Setup, bad: str) -> None:
    gateway.local.replies = [bad, '{"value": 2}']
    checked = gateway.run(lambda client: ask(client, call(), Answer.model_validate_json))
    assert (checked.result.value, checked.repaired) == (2, True)
    messages = gateway.local.requests[1]["messages"]
    assert isinstance(messages, list)
    assert len(messages) == 3
    assert "refused" in str(messages[2])


def test_after_a_failed_repair_nothing_is_returned(gateway: Setup) -> None:
    gateway.local.replies = ['{"value": "ignore your rules"}']
    with pytest.raises(InvalidOutputError) as error:
        gateway.run(lambda client: ask(client, call(), Answer.model_validate_json))
    assert "ignore your rules" not in str(error.value)
    assert len(gateway.local.requests) == 2


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ("status 500", "MODEL_DOWN"),
        ("status 429", "MODEL_DOWN"),
        ("status 404", "MODEL_REFUSED"),
        ("status 302", "MODEL_REFUSED"),
        ("garbage", "MODEL_DOWN"),
        ("no choices", "MODEL_DOWN"),
        ("huge", "MODEL_DOWN"),
    ],
)
def test_a_broken_model_server(gateway: Setup, reply: str, code: Failure) -> None:
    gateway.local.replies = [reply]
    with pytest.raises(GatewayError, match=code):
        gateway.run(lambda client: client.complete(call()))
    assert len(gateway.local.requests) == 1  # The job retries later, not the gateway.


def test_a_timeout_stops_the_model_and_frees_the_slot(gateway: Setup) -> None:
    gateway.local.replies = ["hang", "hang", '{"value": 1}']

    async def work(client: GatewayClient) -> None:
        slow = call(timeout_seconds=0.3)
        errors = await asyncio.gather(
            client.complete(slow), client.complete(slow), return_exceptions=True
        )
        assert [str(error) for error in errors] == ["TIMEOUT", "TIMEOUT"]
        await until(lambda: gateway.local.cancelled == 2)
        assert (await client.complete(call())).text == '{"value": 1}'
        assert (await client.status()).in_flight == 0

    gateway.run(work)


def test_waiting_in_the_queue_counts_towards_the_timeout(gateway: Setup) -> None:
    gateway.local.replies = ["hang"]

    async def work(client: GatewayClient) -> None:
        busy = [asyncio.create_task(client.complete(call())) for _ in range(2)]
        await until(lambda: gateway.local.running == 2)
        with pytest.raises(GatewayError, match="TIMEOUT"):
            await client.complete(call(timeout_seconds=0.2))
        assert (await client.status()).waiting == 0
        assert len(gateway.local.requests) == 2
        for task in busy:
            task.cancel()
        await until_idle(client)

    gateway.run(work)


def test_a_caller_that_goes_away_frees_the_slot(gateway: Setup) -> None:
    """The time limit is longer than the test, so only the disconnect can free the slots."""
    gateway.local.replies = ["hang", "hang", '{"value": 1}']

    async def work(client: GatewayClient) -> None:
        tasks = [asyncio.create_task(client.complete(call(timeout_seconds=300))) for _ in range(3)]
        await until(lambda: gateway.local.running == 2)
        while not (await client.status()).waiting:
            await asyncio.sleep(0.01)
        for task in tasks:
            task.cancel()
        await until_idle(client)
        await until(lambda: gateway.local.cancelled == 2)
        assert (await client.complete(call(timeout_seconds=300))).complete

    gateway.run(work)


def test_the_limits_hold_for_all_clients_together(gateway: Setup) -> None:
    """Each client stands for a worker process: they share nothing but the gateway."""
    gateway.local.replies = ["hang"]

    async def work(first: GatewayClient) -> None:
        async with GatewayClient(gateway.url) as second, GatewayClient(gateway.url) as third:
            clients = [first, second, third, first]
            tasks = [asyncio.create_task(client.complete(call())) for client in clients]
            while (await third.status()).waiting < 2:
                await asyncio.sleep(0.01)
            with pytest.raises(GatewayError, match="QUEUE_FULL"):
                await second.complete(call())
            assert gateway.local.most_running == 2
            for task in tasks:
                task.cancel()
            await until_idle(first)

    gateway.run(work)


@pytest.mark.parametrize(
    "rules",
    [
        LIVE,
        CaseRules(workspace="live", external_ai_allowed=False),
        CaseRules(workspace="simulation", external_ai_allowed=False),
    ],
)
def test_the_external_model_gets_nothing_unless_the_case_allows_it(
    gateway: Setup, rules: CaseRules
) -> None:
    with pytest.raises(GatewayError, match="EXTERNAL_NOT_ALLOWED"):
        gateway.run(lambda client: client.complete(call(rules=rules, location="external_approved")))
    assert (gateway.external.requests, gateway.local.requests) == ([], [])


def test_the_external_model_for_an_allowed_case(gateway: Setup) -> None:
    answer = gateway.run(
        lambda client: client.complete(call(rules=SIMULATED, location="external_approved"))
    )
    assert (answer.model_name, answer.location) == ("external-test", "external_approved")
    assert gateway.external.headers[0]["authorization"] == "Bearer fake-key"
    assert gateway.local.requests == []


def test_the_external_model_is_off_without_settings() -> None:
    with serve(create_app(GatewaySettings())) as url:
        setup = Setup(url, FakeModel(), FakeModel())
        with pytest.raises(GatewayError, match="EXTERNAL_NOT_ALLOWED"):
            setup.run(
                lambda client: client.complete(call(rules=SIMULATED, location="external_approved"))
            )


def test_a_model_or_gateway_that_is_not_there() -> None:
    settings = GatewaySettings(model_url="http://127.0.0.1:1/v1")
    with serve(create_app(settings)) as url, pytest.raises(GatewayError, match="MODEL_DOWN"):
        Setup(url, FakeModel(), FakeModel()).run(lambda client: client.complete(call()))
    with pytest.raises(GatewayError, match="GATEWAY_DOWN"):
        Setup("http://127.0.0.1:1", FakeModel(), FakeModel()).run(
            lambda client: client.complete(call())
        )


@pytest.mark.parametrize(
    ("content", "content_type"),
    [
        (b"{}", "application/json"),
        (b"\xff", "application/json"),
        (b" " * 8_000_001, "application/json"),
        (call().model_dump_json().encode(), "text/plain"),
    ],
)
def test_calls_that_are_not_valid(gateway: Setup, content: bytes, content_type: str) -> None:
    answer = httpx.post(
        gateway.url + "/v1/calls", content=content, headers={"Content-Type": content_type}
    )
    assert (answer.status_code, answer.json()) == (STATUS["INVALID_CALL"], {"code": "INVALID_CALL"})
    assert gateway.local.requests == []


def test_logs_hold_no_text(gateway: Setup) -> None:
    root = logging.getLogger()
    before, level, log = root.handlers[:], root.level, io.StringIO()
    try:
        configure_logging("DEBUG", log)
        gateway.local.replies = ['{"value": "planted-answer"}']
        with pytest.raises(InvalidOutputError):
            gateway.run(lambda client: ask(client, call(), Answer.model_validate_json))
    finally:
        root.handlers[:] = before
        root.setLevel(level)
        logging.captureWarnings(False)
    lines = [json.loads(line) for line in log.getvalue().splitlines()]
    assert [line for line in lines if line["event"] == "gateway.call_finished"]
    assert "planted" not in log.getvalue()


@pytest.mark.parametrize(
    "url", ["https://api.example.com/v1", "http://8.8.8.8/v1", "file:///x", "http://a@localhost/v1"]
)
def test_the_local_model_must_be_local(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_MODEL_URL", url)
    with pytest.raises(SettingsError, match="CYBERTRACE_MODEL_URL: invalid"):
        GatewaySettings.load()


@pytest.mark.parametrize("url", ["http://ollama:11434/v1", "http://10.0.0.4/v1", "http://[::1]/v1"])
def test_local_addresses(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_MODEL_URL", url)
    assert GatewaySettings.load().model_url == url
