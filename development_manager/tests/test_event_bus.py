import asyncio

import pytest

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event
from development_manager.core.exceptions import ComponentError


async def test_concurrent_publishing():
    bus = EventBus()
    received = []

    async def handler(event):
        await asyncio.sleep(0.01)
        received.append(event.payload["number"])

    await bus.subscribe("test.concurrent", handler)

    events = [
        Event(name="test.concurrent", payload={"number": n})
        for n in range(100)
    ]

    await asyncio.gather(*(bus.publish(event) for event in events))

    assert len(received) == 100
    assert len(set(received)) == 100


async def test_concurrency_limit():
    bus = EventBus(
        handler_timeout_seconds=5,
        max_concurrent_handlers=5,
    )

    async def handler(event):
        await asyncio.sleep(0.1)

    await bus.subscribe("test.load", handler)

    events = [Event(name="test.load") for _ in range(50)]
    await asyncio.gather(*(bus.publish(event) for event in events))

    stats = bus.stats
    assert stats["peak_active_handlers"] <= 5
    assert stats["successful_calls"] == 50


async def test_duplicate_subscription_raises():
    bus = EventBus()

    async def handler(event):
        pass

    await bus.subscribe("test.event", handler)

    with pytest.raises(ComponentError):
        await bus.subscribe("test.event", handler)


async def test_unsubscribe():
    bus = EventBus()
    received = []

    async def handler(event):
        received.append(event.name)

    subscription = await bus.subscribe("test.event", handler)
    await bus.publish(Event(name="test.event"))

    assert received == ["test.event"]

    removed = await bus.unsubscribe(subscription)
    assert removed is True

    await bus.publish(Event(name="test.event"))
    assert received == ["test.event"]


async def test_handler_timeout():
    bus = EventBus(handler_timeout_seconds=0.5)

    async def slow_handler(event):
        await asyncio.sleep(2)

    await bus.subscribe("test.timeout", slow_handler)
    await bus.publish(Event(name="test.timeout"))

    assert bus.stats["timeout_calls"] == 1
    assert bus.stats["failed_calls"] == 1
    assert bus.stats["active_handlers"] == 0