"""Overlapping cancellation and queue eviction must preserve the concurrency limit."""

import asyncio

from cybertrace.gateway.queue import CallQueue


def test_cancelling_an_evicted_waiter_does_not_grant_an_extra_slot() -> None:
    async def scenario() -> None:
        queue = CallQueue(in_flight=1, capacity=1)
        await queue.take("conversation")
        displaced = asyncio.create_task(queue.take("report"))
        await asyncio.sleep(0)
        urgent = asyncio.create_task(queue.take("conversation"))
        asyncio.get_running_loop().call_soon(displaced.cancel)
        await asyncio.gather(displaced, return_exceptions=True)
        try:
            assert not urgent.done(), "the first caller still owns the only slot"
        finally:
            queue.release()
            await urgent
            queue.release()

    asyncio.run(scenario())
