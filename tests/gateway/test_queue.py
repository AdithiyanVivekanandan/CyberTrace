"""The order of waiting calls. The clock is fake and tasks take turns, so timing cannot matter."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from cybertrace.gateway.queue import SECONDS_PER_RANK, CallQueue
from cybertrace.gateway.schemas import GatewayError, Priority


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


class Scene:
    """One slot, taken from the start. Waiting calls note their name when they get it."""

    def __init__(self, capacity: int = 10) -> None:
        self.clock = Clock()
        self.queue = CallQueue(1, capacity, self.clock)
        self.order: list[str] = []
        self.tasks: dict[str, asyncio.Task[None]] = {}

    async def add(self, name: str, priority: Priority) -> None:
        async def call() -> None:
            async with self.queue.slot(priority):
                self.order.append(name)

        self.tasks[name] = asyncio.create_task(call())
        await settle()


def play(scenario: Callable[[], Awaitable[None]]) -> None:
    async def run() -> None:
        await asyncio.wait_for(scenario(), timeout=10)

    asyncio.run(run())


def test_urgent_calls_go_first_and_equal_ones_in_order() -> None:
    async def scenario() -> None:
        scene = Scene()
        await scene.queue.take("report")
        for name, priority in (
            ("report", "report"),
            ("correlation", "correlation"),
            ("extraction", "extraction"),
            ("reply 1", "conversation"),
            ("reply 2", "conversation"),
        ):
            scene.clock.now += 1
            await scene.add(name, priority)  # type: ignore[arg-type]
        scene.queue.release()
        await asyncio.gather(*scene.tasks.values())
        assert scene.order == ["reply 1", "reply 2", "extraction", "correlation", "report"]
        assert (scene.queue.running, scene.queue.waiting) == (0, [])

    play(scenario)


def test_a_low_priority_call_moves_while_replies_keep_coming() -> None:
    """For every slot that frees up there is a newer reply. The report still gets its turn."""

    async def scenario() -> None:
        clock = Clock()
        queue = CallQueue(1, 10, clock)
        await queue.take("conversation")
        report = asyncio.create_task(queue.take("report"))
        await settle()
        while not report.done():
            assert clock.now <= 3 * SECONDS_PER_RANK, "the report never ran"
            clock.now += SECONDS_PER_RANK / 5
            reply = asyncio.create_task(queue.take("conversation"))
            await settle()
            queue.release()
            await settle()
            assert reply.done() != report.done()
        assert clock.now > 2 * SECONDS_PER_RANK  # Until then the replies went first.
        reply.cancel()
        await settle()

    play(scenario)


def test_a_full_queue_refuses_work_but_makes_room_for_replies() -> None:
    async def scenario() -> None:
        scene = Scene(capacity=2)
        await scene.queue.take("conversation")
        await scene.add("extraction", "extraction")
        await scene.add("report", "report")
        with pytest.raises(GatewayError, match="QUEUE_FULL"):
            await scene.queue.take("extraction")
        await scene.add("reply 1", "conversation")
        await scene.add("reply 2", "conversation")
        for dropped in ("report", "extraction"):
            with pytest.raises(GatewayError, match="QUEUE_FULL"):
                await scene.tasks[dropped]
        with pytest.raises(GatewayError, match="QUEUE_FULL"):
            await scene.queue.take("conversation")
        scene.queue.release()
        await asyncio.gather(scene.tasks["reply 1"], scene.tasks["reply 2"])
        assert scene.order == ["reply 1", "reply 2"]
        assert scene.queue.running == 0

    play(scenario)


def test_a_cancelled_call_leaves_the_queue() -> None:
    async def scenario() -> None:
        scene = Scene()
        await scene.queue.take("conversation")
        await scene.add("gone", "conversation")
        await scene.add("stays", "report")
        scene.tasks["gone"].cancel()
        scene.queue.release()  # Before the cancelled task has run.
        await scene.tasks["stays"]
        assert scene.order == ["stays"]
        assert (scene.queue.running, scene.queue.waiting) == (0, [])

    play(scenario)


def test_a_call_cancelled_just_after_getting_its_slot_gives_it_back() -> None:
    async def scenario() -> None:
        scene = Scene()
        await scene.queue.take("conversation")
        await scene.add("gone", "conversation")
        scene.queue.release()  # Hands over the slot, but the task has not run yet.
        scene.tasks["gone"].cancel()
        await settle()
        assert scene.order == []
        assert scene.queue.running == 0

    play(scenario)
