import asyncio
import threading

import pytest

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event


async def test_sync_handler_does_not_block_loop():
    bus = EventBus(handler_timeout_seconds=2)
    release = threading.Event()

    def handler(event):
        if not release.wait(0.5):
            raise RuntimeError("Event loop blocked")

    async def heartbeat():
        await asyncio.sleep(0.02)
        release.set()

    await bus.subscribe("sync", handler)

    await asyncio.gather(
        bus.publish(Event(name="sync")),
        heartbeat(),
    )

    assert bus.stats["successful_calls"] == 1
    assert bus.stats["failed_calls"] == 0


async def test_sync_handler_runs_outside_event_loop_thread():
    bus = EventBus()
    main_thread = threading.get_ident()
    received = []

    def handler(event):
        received.append(threading.get_ident())

    await bus.subscribe("sync", handler)
    await bus.publish(Event(name="sync"))

    assert len(received) == 1
    assert received[0] != main_thread


async def test_sync_timeout_retains_capacity_until_finished():
    bus = EventBus(
        max_concurrent_handlers=1,
        handler_timeout_seconds=0.03,
    )

    started = threading.Event()
    release = threading.Event()
    second_started = asyncio.Event()

    def slow(event):
        started.set()
        release.wait(1)

    async def second(event):
        second_started.set()

    await bus.subscribe("slow", slow)
    await bus.subscribe("second", second)

    first_task = asyncio.create_task(
        bus.publish(Event(name="slow"))
    )

    second_task = None

    try:
        assert await asyncio.to_thread(started.wait, 1)

        second_task = asyncio.create_task(
            bus.publish(Event(name="second"))
        )

        await asyncio.sleep(0.08)

        assert not second_started.is_set()

    finally:
        release.set()

        if second_task is not None:
            await asyncio.gather(first_task, second_task)
        else:
            await first_task

    assert second_started.is_set()
    assert bus.stats["timeout_calls"] == 1
    assert bus.stats["active_handlers"] == 0


async def test_sync_cancellation_retains_capacity():
    bus = EventBus(max_concurrent_handlers=1)

    started = threading.Event()
    release = threading.Event()
    second_started = asyncio.Event()

    def slow(event):
        started.set()
        release.wait(1)

    async def second(event):
        second_started.set()

    await bus.subscribe("slow", slow)
    await bus.subscribe("second", second)

    first_task = asyncio.create_task(
        bus.publish(Event(name="slow"))
    )

    second_task = None

    try:
        assert await asyncio.to_thread(started.wait, 1)

        first_task.cancel()

        second_task = asyncio.create_task(
            bus.publish(Event(name="second"))
        )

        await asyncio.sleep(0.03)

        assert not second_started.is_set()

    finally:
        release.set()

        tasks = [first_task]

        if second_task is not None:
            tasks.append(second_task)

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )

    assert bus.stats["cancelled_calls"] == 1
    assert bus.stats["active_handlers"] == 0
    assert second_started.is_set()


async def test_sync_handler_returning_awaitable():
    bus = EventBus()
    received = []

    async def work(event):
        received.append(event.name)

    def handler(event):
        return work(event)

    await bus.subscribe("mixed", handler)
    await bus.publish(Event(name="mixed"))

    assert received == ["mixed"]
    assert bus.stats["successful_calls"] == 1


async def test_async_callable_handler():
    bus = EventBus()
    received = []

    class Handler:
        async def __call__(self, event):
            received.append(event.name)

    await bus.subscribe("async", Handler())
    await bus.publish(Event(name="async"))

    assert received == ["async"]
    assert bus.stats["successful_calls"] == 1
