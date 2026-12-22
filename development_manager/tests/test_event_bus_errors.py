import asyncio

import pytest

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event


async def test_handler_failure_isolation():
    bus = EventBus()
    received = []

    async def broken(event):
        raise RuntimeError("Handler failed")

    async def healthy(event):
        received.append(event.name)

    await bus.subscribe("test.event", broken)
    await bus.subscribe("test.event", healthy)

    assert await bus.publish(Event(name="test.event")) == 2

    assert received == ["test.event"]
    assert bus.stats["successful_calls"] == 1
    assert bus.stats["failed_calls"] == 1
    assert bus.stats["active_handlers"] == 0


@pytest.mark.parametrize("asynchronous", [True, False])
async def test_handler_timeout_error_is_not_bus_timeout(asynchronous):
    bus = EventBus(handler_timeout_seconds=1)

    async def async_handler(event):
        raise TimeoutError("Internal handler error")

    def sync_handler(event):
        raise TimeoutError("Internal handler error")

    handler = async_handler if asynchronous else sync_handler

    await bus.subscribe("test.event", handler)
    await bus.publish(Event(name="test.event"))

    assert bus.stats["failed_calls"] == 1
    assert bus.stats["timeout_calls"] == 0
    assert bus.stats["active_handlers"] == 0


@pytest.mark.parametrize("self_cancel", [True, False])
async def test_handler_cancellation_isolated(self_cancel):
    bus = EventBus()
    received = []

    async def cancelled(event):
        if self_cancel:
            asyncio.current_task().cancel()
            await asyncio.sleep(0)
        else:
            raise asyncio.CancelledError()

    async def healthy(event):
        received.append(event.name)

    await bus.subscribe("test.event", cancelled)
    await bus.subscribe("test.event", healthy)

    result = await asyncio.wait_for(
        bus.publish(Event(name="test.event")),
        timeout=1,
    )

    assert result == 2
    assert received == ["test.event"]
    assert bus.stats["cancelled_calls"] == 1
    assert bus.stats["failed_calls"] == 1
    assert bus.stats["successful_calls"] == 1
    assert bus.stats["active_handlers"] == 0


async def test_cancelled_publish_releases_capacity():
    bus = EventBus(max_concurrent_handlers=1)

    started = asyncio.Event()
    finished = asyncio.Event()

    async def slow(event):
        started.set()

        try:
            await asyncio.sleep(10)
        finally:
            finished.set()

    async def healthy(event):
        pass

    await bus.subscribe("test.slow", slow)
    await bus.subscribe("test.healthy", healthy)

    task = asyncio.create_task(
        bus.publish(Event(name="test.slow"))
    )

    await asyncio.wait_for(started.wait(), timeout=1)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert finished.is_set()
    assert bus.stats["active_handlers"] == 0
    assert bus.stats["cancelled_calls"] == 1

    assert await asyncio.wait_for(
        bus.publish(Event(name="test.healthy")),
        timeout=1,
    ) == 1


async def test_suppressed_timeout_is_still_timeout():
    bus = EventBus(handler_timeout_seconds=0.02)

    async def handler(event):
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            return

    await bus.subscribe("test.event", handler)

    await asyncio.wait_for(
        bus.publish(Event(name="test.event")),
        timeout=1,
    )

    assert bus.stats["timeout_calls"] == 1
    assert bus.stats["failed_calls"] == 1
    assert bus.stats["successful_calls"] == 0
    assert bus.stats["active_handlers"] == 0


async def test_timeout_executes_handler_cleanup():
    bus = EventBus(handler_timeout_seconds=0.02)
    finished = asyncio.Event()

    async def handler(event):
        try:
            await asyncio.sleep(10)
        finally:
            finished.set()

    await bus.subscribe("test.event", handler)
    await bus.publish(Event(name="test.event"))

    assert finished.is_set()
    assert bus.stats["timeout_calls"] == 1
    assert bus.stats["active_handlers"] == 0
