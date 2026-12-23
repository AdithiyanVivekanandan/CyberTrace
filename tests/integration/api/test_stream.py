"""The live update stream: every update once and in order, and only while access lasts."""

import json
import random
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from uuid import UUID

import httpx
import pytest

from cybertrace.domains.stream import service
from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.world import People, World, add_people, add_world, send
from tests.processes import wait_until

UPDATES = 1_000


@pytest.fixture
def people(api_url: str, migrated_server: PostgresServer) -> People:
    api = Api(api_url, migrated_server)
    try:
        return add_people(api)
    finally:
        api.client.close()


@pytest.fixture(autouse=True)
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "POLL_S", 0.01)


def emit(api: Api, case_id: UUID, count: int) -> None:
    """Each update commits on its own, as each change of the system does."""
    with api.admin() as admin:
        for _ in range(count):
            admin.execute(
                "SELECT audit.emit(%s, 'alert', '{\"code\": \"evidence_mismatch\"}')", (case_id,)
            )


@contextmanager
def opened(api: Api, token: str, world: World, last: int | None = None) -> Iterator[httpx.Response]:
    headers = api.cookie(token)
    if last is not None:
        headers["Last-Event-ID"] = str(last)
    path = f"/v1/cases/{world.case_id}/stream"
    with api.client.stream("GET", path, headers=headers) as response:
        yield response


def numbers(lines: Iterator[str]) -> Iterator[int]:
    """The id of each event, checked against the number inside it."""
    last = 0
    for line in lines:
        if line.startswith("id: "):
            last = int(line[4:])
        elif line.startswith("data: "):
            assert json.loads(line[6:])["seq"] == last
            yield last


def test_disconnects_at_random_lose_and_repeat_nothing(
    api: Api, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "MAX_PER_USER", 10_000)  # Closed streams free their place late.
    world, token = add_world(api, people), people.tokens["lead"]
    stop_after = random.Random(7)  # noqa: S311 - not a secret
    with ThreadPoolExecutor(2) as threads:  # Two writers, so numbers are taken concurrently.
        writers = [threads.submit(emit, api, world.case_id, UPDATES // 2) for _ in range(2)]
        seen: list[int] = []
        while len(seen) < UPDATES:
            wanted = stop_after.randint(1, 80)
            with opened(api, token, world, seen[-1] if seen else 0) as response:
                assert response.status_code == 200, response.read()
                for number in numbers(response.iter_lines()):
                    seen.append(number)
                    wanted -= 1
                    if not wanted or len(seen) == UPDATES:
                        break
        for writer in writers:
            writer.result()
    assert seen == list(range(1, UPDATES + 1))


def test_without_last_event_id_only_new_updates_come(api: Api, people: People) -> None:
    world = add_world(api, people)
    emit(api, world.case_id, 3)
    with opened(api, people.tokens["viewer"], world) as response:
        lines = response.iter_lines()
        assert next(lines) == ": connected"
        emit(api, world.case_id, 1)
        assert next(numbers(lines)) == 4


@pytest.mark.parametrize(("last", "status"), [("x", 422), ("-1", 422), ("5", 409)])
def test_an_impossible_last_event_id_is_refused(
    api: Api, people: People, last: str, status: int
) -> None:
    world = add_world(api, people)
    headers = api.cookie(people.tokens["lead"]) | {"Last-Event-ID": last}
    response = api.client.get(f"/v1/cases/{world.case_id}/stream", headers=headers)
    assert response.status_code == status


def log_out(api: Api, token: str, world: World) -> None:
    send(api, token, "POST", "/v1/auth/logout")


def remove_member(api: Api, token: str, world: World) -> None:
    with api.admin() as admin:
        admin.execute(
            "UPDATE control.case_members SET revoked_at = now() WHERE case_id = %s",
            (world.case_id,),
        )


@pytest.mark.parametrize("lose", [log_out, remove_member])
def test_a_stream_ends_when_access_is_gone(
    api: Api, people: People, lose: Callable[[Api, str, World], None]
) -> None:
    world = add_world(api, people)
    token = api.log_in(people.users["member"])
    with opened(api, token, world) as response:
        lines = response.iter_lines()
        assert next(lines) == ": connected"
        lose(api, token, world)
        emit(api, world.case_id, 1)
        assert list(numbers(lines)) == []  # It ends by itself, and the update is not sent.


def test_an_open_stream_does_not_keep_an_idle_session_alive(api: Api, people: People) -> None:
    world = add_world(api, people)
    token = api.log_in(people.users["lead"])
    last_seen = "SELECT max(last_seen_at) FROM control.sessions WHERE user_id = %s"
    user = people.users["lead"].user_id
    with api.admin() as admin:
        before = admin.execute(last_seen, (user,)).fetchone()
    with opened(api, token, world) as response:  # Nor does opening it, or reconnecting.
        lines = response.iter_lines()
        assert next(lines) == ": connected"
        received = numbers(lines)
        for _ in range(3):
            emit(api, world.case_id, 1)
            next(received)
        with api.admin() as admin:
            assert admin.execute(last_seen, (user,)).fetchone() == before


def test_one_user_has_a_limited_number_of_streams(
    api: Api, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "MAX_PER_USER", 1)
    monkeypatch.setattr(service, "HEARTBEAT_S", 0.02)
    world, token = add_world(api, people), people.tokens["member"]

    def status() -> int:
        with opened(api, token, world) as response:  # The body never ends, so it is not read.
            return response.status_code

    with opened(api, token, world) as response:
        lines = response.iter_lines()  # Dropping the iterator would close the stream.
        assert next(lines) == ": connected"
        with opened(api, token, world) as second:
            assert second.status_code == 429
    wait_until(lambda: status() == 200)  # The place is free again once it is closed.
