import pytest
from fastapi.testclient import TestClient

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event
from development_manager.core.event_types import EventType
from jarvis.gateway.api.websocket import WebSocketManager
from jarvis.gateway.api.server import app


@pytest.mark.asyncio
async def test_connect_and_disconnect():
    from unittest.mock import AsyncMock

    manager = WebSocketManager(EventBus())
    websocket = AsyncMock()

    await manager.connect(websocket)

    websocket.accept.assert_awaited_once()
    assert websocket in manager.clients

    await manager.disconnect(websocket)
    assert websocket not in manager.clients


@pytest.mark.asyncio
async def test_broadcast_sends_event_to_client():
    from unittest.mock import AsyncMock

    manager = WebSocketManager(EventBus())
    websocket = AsyncMock()
    manager.clients.add(websocket)

    event = Event(
        name=EventType.APPLICATION_STARTED.value,
        payload={"status": "running"},
    )

    await manager.broadcast(event)

    websocket.send_json.assert_awaited_once()
    message = websocket.send_json.await_args.args[0]

    assert message["name"] == event.name
    assert message["payload"] == {"status": "running"}
    assert message["event_id"] == event.event_id


@pytest.mark.asyncio
async def test_broadcast_sends_to_multiple_clients():
    from unittest.mock import AsyncMock

    manager = WebSocketManager(EventBus())
    clients = [AsyncMock(), AsyncMock(), AsyncMock()]

    manager.clients.update(clients)

    await manager.broadcast(Event(name=EventType.APPLICATION_STARTED.value))

    for client in clients:
        client.send_json.assert_awaited_once()


@pytest.mark.asyncio
async def test_failed_client_is_removed():
    from unittest.mock import AsyncMock

    manager = WebSocketManager(EventBus())
    websocket = AsyncMock()
    websocket.send_json.side_effect = RuntimeError("Connection lost")
    manager.clients.add(websocket)

    await manager.broadcast(Event(name=EventType.APPLICATION_STARTED.value))

    assert websocket not in manager.clients


@pytest.mark.asyncio
async def test_start_subscribes_to_event_types():
    event_bus = EventBus()
    manager = WebSocketManager(event_bus)

    await manager.start()

    assert len(manager.subscriptions) == len(EventType)

    for event_type in EventType:
        assert await event_bus.handler_count(event_type.value) == 1

    await manager.stop()


@pytest.mark.asyncio
async def test_start_does_not_duplicate_subscriptions():
    event_bus = EventBus()
    manager = WebSocketManager(event_bus)

    await manager.start()
    await manager.start()

    assert len(manager.subscriptions) == len(EventType)

    await manager.stop()


@pytest.mark.asyncio
async def test_stop_unsubscribes_and_closes_clients():
    from unittest.mock import AsyncMock

    event_bus = EventBus()
    manager = WebSocketManager(event_bus)
    websocket = AsyncMock()

    await manager.start()
    manager.clients.add(websocket)

    await manager.stop()

    assert not manager.subscriptions
    assert not manager.clients
    websocket.close.assert_awaited_once()

    for event_type in EventType:
        assert await event_bus.handler_count(event_type.value) == 0


def test_websocket_endpoint_receives_events(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")
    with TestClient(app) as client:
        with client.websocket_connect("/ws/events") as websocket:
            event = Event(
                name=EventType.APPLICATION_STARTED.value,
                payload={"test": True},
            )

            import asyncio
            from jarvis.gateway.api.server import wf_app

            asyncio.run(wf_app.publish_event(event))

            message = websocket.receive_json()

            assert message["name"] == event.name
            assert message["payload"] == {"test": True}

