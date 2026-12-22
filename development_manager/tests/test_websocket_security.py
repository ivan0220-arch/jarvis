from copy import deepcopy
from unittest.mock import AsyncMock

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event
from jarvis.gateway.api.websocket import WebSocketManager


async def test_websocket_masks_sensitive_fields():
    manager = WebSocketManager(EventBus())
    client = AsyncMock()

    manager.clients.add(client)

    payload = {
        "password": "private-user-password",
        "nested": {
            "api_key": "private-api-value",
            "access_token": "private-access-token",
        },
        "headers": {
            "Authorization": "Bearer private-token-123456",
            "Cookie": "jarvis_session=private-session",
        },
    }

    original = deepcopy(payload)

    await manager.broadcast(
        Event(name="security.test", payload=payload)
    )

    message = client.send_json.await_args.args[0]
    result = message["payload"]

    assert result["password"] == "***"
    assert result["nested"]["api_key"] == "***"
    assert result["nested"]["access_token"] == "***"
    assert result["headers"]["Authorization"] == "***"
    assert result["headers"]["Cookie"] == "***"

    assert payload == original


async def test_websocket_masks_nested_text():
    manager = WebSocketManager(EventBus())
    client = AsyncMock()

    manager.clients.add(client)

    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"

    payload = {
        "results": [
            {
                "message": f"Tool returned {secret}",
                "success": True,
                "count": 42,
                "value": None,
            }
        ]
    }

    await manager.broadcast(
        Event(name="security.test", payload=payload)
    )

    result = client.send_json.await_args.args[0]["payload"]
    item = result["results"][0]

    assert secret not in item["message"]
    assert item["success"] is True
    assert item["count"] == 42
    assert item["value"] is None

    assert secret in payload["results"][0]["message"]


async def test_websocket_preserves_normal_payload():
    manager = WebSocketManager(EventBus())
    client = AsyncMock()

    manager.clients.add(client)

    payload = {
        "status": "running",
        "count": 5,
        "token_usage": 150,
        "items": ["first", "second"],
    }

    event = Event(name="normal.event", payload=payload)

    await manager.broadcast(event)

    result = client.send_json.await_args.args[0]

    assert result["event_id"] == event.event_id
    assert result["name"] == "normal.event"
    assert result["payload"] == payload
