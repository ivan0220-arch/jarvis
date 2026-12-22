import asyncio

import pytest

from development_manager.core.event_bus import EventBus
from development_manager.core.events import (
    Event,
    EventSubscription,
)
from development_manager.core.exceptions import ComponentError


async def test_subscription_snapshot():
    bus = EventBus(max_concurrent_handlers=1)

    started = asyncio.Event()
    release = asyncio.Event()
    received = []

    async def first(event):
        started.set()
        await release.wait()
        received.append("first")

    async def second(event):
        received.append("second")

    async def third(event):
        received.append("third")

    await bus.subscribe("test", first)
    subscription = await bus.subscribe("test", second)

    task = asyncio.create_task(
        bus.publish(Event(name="test"))
    )

    await asyncio.wait_for(started.wait(), timeout=1)

    try:
        assert await bus.unsubscribe(subscription)

        await bus.subscribe("test", third)

    finally:
        release.set()

    assert await task == 2
    assert received == ["first", "second"]

    received.clear()

    assert await bus.publish(Event(name="test")) == 2
    assert received == ["first", "third"]


async def test_clear_during_publication():
    bus = EventBus()
    started = asyncio.Event()
    release = asyncio.Event()

    async def handler(event):
        started.set()
        await release.wait()

    await bus.subscribe("test", handler)

    task = asyncio.create_task(
        bus.publish(Event(name="test"))
    )

    await asyncio.wait_for(started.wait(), timeout=1)

    try:
        await bus.clear()
        assert await bus.handler_count("test") == 0
    finally:
        release.set()

    assert await task == 1
    assert await bus.publish(Event(name="test")) == 0
    assert bus.stats["successful_calls"] == 1


async def test_concurrent_duplicate_subscription():
    bus = EventBus()

    async def handler(event):
        pass

    results = await asyncio.gather(
        *(bus.subscribe("test", handler) for _ in range(20)),
        return_exceptions=True,
    )

    assert sum(
        isinstance(result, EventSubscription)
        for result in results
    ) == 1

    assert sum(
        isinstance(result, ComponentError)
        for result in results
    ) == 19

    assert await bus.handler_count("test") == 1


async def test_stale_subscription_cannot_remove_new():
    bus = EventBus()

    async def handler(event):
        pass

    old = await bus.subscribe("test", handler)

    assert await bus.unsubscribe(old)

    new = await bus.subscribe("test", handler)

    assert old != new
    assert not await bus.unsubscribe(old)
    assert await bus.handler_count("test") == 1


async def test_handler_can_unsubscribe_itself():
    bus = EventBus()

    async def handler(event):
        await bus.unsubscribe(subscription)

    subscription = await bus.subscribe("test", handler)

    assert await bus.publish(Event(name="test")) == 1
    assert await bus.publish(Event(name="test")) == 0


async def test_unknown_events_do_not_allocate_handlers():
    bus = EventBus()

    for number in range(200):
        name = f"unknown.{number}"
        assert await bus.handler_count(name) == 0
        assert await bus.publish(Event(name=name)) == 0

    assert len(bus._handlers) == 0
    assert bus.stats["successful_calls"] == 0


async def test_nested_depth_limit():
    bus = EventBus(max_concurrent_handlers=1)
    received = []

    async def handler(event):
        number = int(event.name.split(".")[1])
        received.append(number)

        if number == 15:
            with pytest.raises(ComponentError):
                await bus.publish(Event(name="depth.16"))
        else:
            await bus.publish(
                Event(name=f"depth.{number + 1}")
            )

    for number in range(18):
        await bus.subscribe(f"depth.{number}", handler)

    await bus.publish(Event(name="depth.0"))

    assert received == list(range(16))
    assert bus.stats["successful_calls"] == 16
    assert bus.stats["active_handlers"] == 0


async def test_event_bus_load():
    bus = EventBus(
        max_concurrent_handlers=5,
        handler_timeout_seconds=5,
    )

    received = []

    def make_handler(handler_number):
        async def handler(event):
            await asyncio.sleep(0)
            received.append(
                (handler_number, event.payload["number"])
            )

        return handler

    for number in range(3):
        await bus.subscribe("load", make_handler(number))

    await asyncio.wait_for(
        asyncio.gather(*(
            bus.publish(
                Event(
                    name="load",
                    payload={"number": number},
                )
            )
            for number in range(300)
        )),
        timeout=10,
    )

    assert len(received) == 900
    assert len(set(received)) == 900
    assert bus.stats["successful_calls"] == 900
    assert bus.stats["peak_active_handlers"] <= 5
    assert bus.stats["active_handlers"] == 0
    assert bus.stats["failed_calls"] == 0


async def test_cancel_queued_publication():
    bus = EventBus(max_concurrent_handlers=1)
    started = asyncio.Event()
    release = asyncio.Event()
    received = []

    async def first(event):
        started.set()
        await release.wait()

    async def queued(event):
        received.append("queued")

    await bus.subscribe("first", first)
    await bus.subscribe("queued", queued)

    active = asyncio.create_task(
        bus.publish(Event(name="first"))
    )

    await asyncio.wait_for(started.wait(), timeout=1)

    waiting = asyncio.create_task(
        bus.publish(Event(name="queued"))
    )

    await asyncio.sleep(0)

    try:
        waiting.cancel()

        with pytest.raises(asyncio.CancelledError):
            await waiting

    finally:
        release.set()
        await active

    assert received == []
    assert bus.stats["active_handlers"] == 0

    await bus.publish(Event(name="queued"))

    assert received == ["queued"]


@pytest.mark.parametrize("subscription_id", [None, "", []])
async def test_invalid_subscription_id(subscription_id):
    bus = EventBus()

    subscription = EventSubscription(
        event_name="test",
        subscription_id=subscription_id,
    )

    with pytest.raises(ComponentError):
        await bus.unsubscribe(subscription)
