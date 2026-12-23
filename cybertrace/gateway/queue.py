import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from cybertrace.gateway.schemas import GatewayError, Priority

RANK: dict[Priority, int] = {"conversation": 0, "extraction": 1, "correlation": 2, "report": 3}
SECONDS_PER_RANK = 30


@dataclass(eq=False)
class Waiting:
    rank: int
    since: float
    turn: asyncio.Future[None]

    def urgency(self) -> float:
        """Lower goes first. Waiting makes a call more urgent, so low priorities also move."""
        return self.rank + self.since / SECONDS_PER_RANK


class CallQueue:
    """Lets a fixed number of calls run at once. The rest wait in a queue of limited length."""

    def __init__(
        self, in_flight: int, capacity: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.in_flight = in_flight
        self.capacity = capacity
        self.clock = clock
        self.running = 0
        self.waiting: list[Waiting] = []

    @asynccontextmanager
    async def slot(self, priority: Priority) -> AsyncIterator[None]:
        await self.take(priority)
        try:
            yield
        finally:
            self.release()

    async def take(self, priority: Priority) -> None:
        if self.running < self.in_flight:
            self.running += 1
            return
        turn = asyncio.get_running_loop().create_future()
        entry = Waiting(RANK[priority], self.clock(), turn)
        self.make_room(entry)
        self.waiting.append(entry)
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled() and turn.exception() is None:
                self.release()  # The slot was handed over just before the cancellation.
            raise
        finally:
            if entry in self.waiting:
                self.waiting.remove(entry)

    def make_room(self, entry: Waiting) -> None:
        """If the queue is full, a reply takes the place of the least urgent other call."""
        if len(self.waiting) < self.capacity:
            return
        others = [other for other in self.waiting if other.rank > 0 and not other.turn.done()]
        if entry.rank > 0 or not others:
            raise GatewayError("QUEUE_FULL")
        dropped = max(others, key=Waiting.urgency)
        self.waiting.remove(dropped)
        dropped.turn.set_exception(GatewayError("QUEUE_FULL"))

    def release(self) -> None:
        """Hand the slot to the most urgent waiting call, or free it."""
        ready = [entry for entry in self.waiting if not entry.turn.done()]
        if not ready:
            self.running -= 1
            return
        entry = min(ready, key=Waiting.urgency)
        self.waiting.remove(entry)
        entry.turn.set_result(None)
