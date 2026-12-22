import asyncio

import pytest

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event
from development_manager.core.exceptions import ComponentError


async def test_nested_publish_with_single_slot():
    bus = EventBus(
        max_concurrent_handlers=1,
        handler_timeout_seconds=0.3,
    )

    received = []

    async def parent(event):
        received.append("parent-start")
        await bus.publish(Event(name="child"))
        received.append("parent-end")

    async def child(event):
        received.append("child")

    await bus.subscribe("parent", parent)
    await bus.subscribe("child", child)

    await asyncio.wait_for(
        bus.publish(Event(name="parent")),
        timeout=1,
    )

    assert received == [
        "parent-start",
        "child",
        "parent-end",
    ]

    assert bus.stats["successful_calls"] == 2
    assert bus.stats["timeout_calls"] == 0


async def test_nested_publish_when_all_slots_occupied():
    bus = EventBus(
        max_concurrent_handlers=2,
        handler_timeout_seconds=0.3,
    )

    barrier = asyncio.Barrier(2)
    received = []

    async def parent(event):
        await barrier.wait()
        await bus.publish(Event(name="child"))

    async def child(event):
        received.append("child")

    await bus.subscribe("parent", parent)
    await bus.subscribe("child", child)

    await asyncio.wait_for(
        asyncio.gather(
            bus.publish(Event(name="parent")),
            bus.publish(Event(name="parent")),
        ),
        timeout=1,
    )

    assert len(received) == 2
    assert bus.stats["successful_calls"] == 4
    assert bus.stats["peak_active_handlers"] <= 2


async def test_nested_handlers_execute_sequentially():
    bus = EventBus(
        max_concurrent_handlers=1,
        handler_timeout_seconds=0.3,
    )

    received = []

    async def parent(event):
        await bus.publish(Event(name="child"))

    async def first(event):
        received.append("first-start")
        await asyncio.sleep(0)
        received.append("first-end")

    async def second(event):
        received.append("second")

    await bus.subscribe("parent", parent)
    await bus.subscribe("child", first)
    await bus.subscribe("child", second)

    await bus.publish(Event(name="parent"))

    assert received == [
        "first-start",
        "first-end",
        "second",
    ]

    assert bus.stats["successful_calls"] == 3
    assert bus.stats["peak_active_handlers"] <= 1


async def test_recursive_event_rejected():
    bus = EventBus(
        max_concurrent_handlers=1,
        handler_timeout_seconds=0.3,
    )

    received = []

    async def handler(event):
        with pytest.raises(ComponentError):
            await bus.publish(Event(name="recursive"))

        received.append("rejected")

    await bus.subscribe("recursive", handler)
    await bus.publish(Event(name="recursive"))

    assert received == ["rejected"]
    assert bus.stats["timeout_calls"] == 0


async def test_nested_parallel_task_rejected():
    bus = EventBus(
        max_concurrent_handlers=1,
        handler_timeout_seconds=0.3,
    )

    received = []

    async def parent(event):
        with pytest.raises(ComponentError):
            await asyncio.create_task(
                bus.publish(Event(name="child"))
            )

        received.append("rejected")

    async def child(event):
        received.append("child")

    await bus.subscribe("parent", parent)
    await bus.subscribe("child", child)

    await bus.publish(Event(name="parent"))

    assert received == ["rejected"]


async def test_nested_publish_to_another_bus():
    first = EventBus(max_concurrent_handlers=1)
    second = EventBus(max_concurrent_handlers=1)

    received = []

    async def parent(event):
        await second.publish(Event(name="child"))

    async def child(event):
        received.append("child")

    await first.subscribe("parent", parent)
    await second.subscribe("child", child)

    await asyncio.wait_for(
        first.publish(Event(name="parent")),
        timeout=1,
    )

    assert received == ["child"]


async def test_nested_publish_cancellation_releases_slot():
    bus = EventBus(max_concurrent_handlers=1)

    started = asyncio.Event()
    finished = asyncio.Event()

    async def parent(event):
        await bus.publish(Event(name="child"))

    async def child(event):
        started.set()

        try:
            await asyncio.sleep(10)
        finally:
            finished.set()

    async def healthy(event):
        pass

    await bus.subscribe("parent", parent)
    await bus.subscribe("child", child)
    await bus.subscribe("healthy", healthy)

    task = asyncio.create_task(
        bus.publish(Event(name="parent"))
    )

    try:
        await asyncio.wait_for(started.wait(), timeout=1)
    finally:
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

    assert finished.is_set()
    assert bus.stats["active_handlers"] == 0

    assert await asyncio.wait_for(
        bus.publish(Event(name="healthy")),
        timeout=1,
    ) == 1
