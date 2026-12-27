import asyncio
from unittest.mock import AsyncMock

import pytest

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event
from development_manager.core.event_types import EventType
from jarvis.gateway.api.websocket import WebSocketManager


async def test_concurrent_start_has_no_duplicate_subscriptions(
    monkeypatch,
):
    bus = EventBus()
    manager = WebSocketManager(bus)
    original = bus.subscribe

    async def delayed_subscribe(*args, **kwargs):
        await asyncio.sleep(0)
        return await original(*args, **kwargs)

    monkeypatch.setattr(bus, "subscribe", delayed_subscribe)

    try:
        await asyncio.gather(manager.start(), manager.start())

        assert len(manager.subscriptions) == len(EventType)

        for event_type in EventType:
            assert await bus.handler_count(event_type.value) == 1
    finally:
        await manager.stop()


async def test_parallel_broadcasts_do_not_overlap():
    manager = WebSocketManager(EventBus())
    client = AsyncMock()

    active = 0
    peak = 0

    async def send(message):
        nonlocal active, peak

        active += 1
        peak = max(peak, active)

        try:
            await asyncio.sleep(0.02)
        finally:
            active -= 1

    client.send_json.side_effect = send

    await manager.connect(client)

    await asyncio.gather(
        manager.broadcast(Event(name="first")),
        manager.broadcast(Event(name="second")),
        manager.broadcast(Event(name="third")),
    )

    assert peak == 1
    assert client.send_json.await_count == 3

    await manager.stop()


async def test_slow_client_does_not_block_delivery():
    manager = WebSocketManager(
        EventBus(),
        send_timeout=0.05,
    )

    slow = AsyncMock()
    healthy = AsyncMock()

    async def blocked_send(message):
        await asyncio.Event().wait()

    slow.send_json.side_effect = blocked_send

    await manager.connect(slow)
    await manager.connect(healthy)

    try:
        await asyncio.wait_for(
            manager.broadcast(Event(name="test.event")),
            timeout=1,
        )

        healthy.send_json.assert_awaited_once()

        assert healthy in manager.clients
        assert slow not in manager.clients

        slow.close.assert_awaited_once()
    finally:
        await manager.stop()


async def test_connect_during_shutdown_is_cleaned():
    manager = WebSocketManager(EventBus())
    client = AsyncMock()

    entered = asyncio.Event()
    release = asyncio.Event()

    async def delayed_accept():
        entered.set()
        await release.wait()

    client.accept.side_effect = delayed_accept

    connecting = asyncio.create_task(manager.connect(client))

    await asyncio.wait_for(entered.wait(), timeout=1)

    try:
        await asyncio.wait_for(manager.stop(), timeout=1)
    finally:
        release.set()
        await asyncio.wait_for(connecting, timeout=1)

    assert client not in manager.clients
    client.close.assert_awaited_once()


async def test_stop_continues_when_client_close_fails():
    manager = WebSocketManager(EventBus())

    broken = AsyncMock()
    healthy = AsyncMock()

    broken.close.side_effect = RuntimeError("close failed")

    await manager.connect(broken)
    await manager.connect(healthy)

    await manager.stop()

    assert not manager.clients

    broken.close.assert_awaited_once()
    healthy.close.assert_awaited_once()


async def test_restart_restores_subscriptions():
    bus = EventBus()
    manager = WebSocketManager(bus)

    await manager.start()
    await manager.stop()
    await manager.start()

    try:
        assert len(manager.subscriptions) == len(EventType)

        for event_type in EventType:
            assert await bus.handler_count(event_type.value) == 1
    finally:
        await manager.stop()
