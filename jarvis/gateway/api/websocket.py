from __future__ import annotations

import asyncio
import logging

from fastapi import WebSocket
from fastapi.encoders import jsonable_encoder

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event, EventSubscription
from development_manager.core.event_types import EventType
from development_manager.core.secret_masker import mask_sensitive_data


class WebSocketManager:
    def __init__(self, event_bus: EventBus) -> None:
        self.event_bus = event_bus
        self.clients: set[WebSocket] = set()
        self.subscriptions: list[EventSubscription] = []
        self._lock = asyncio.Lock()
        self.logger = logging.getLogger("jarvis.websocket")

    async def start(self) -> None:
        if self.subscriptions:
            return

        for event_type in EventType:
            subscription = await self.event_bus.subscribe(
                event_type.value,
                self.broadcast,
            )
            self.subscriptions.append(subscription)

    async def stop(self) -> None:
        for subscription in self.subscriptions:
            await self.event_bus.unsubscribe(subscription)

        self.subscriptions.clear()

        async with self._lock:
            clients = tuple(self.clients)
            self.clients.clear()

        for client in clients:
            try:
                await client.close()
            except Exception:
                self.logger.debug("WebSocket client close failed", exc_info=True)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.clients.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self.clients.discard(websocket)

    async def broadcast(self, event: Event) -> None:
        message = jsonable_encoder({
            "event_id": event.event_id,
            "name": event.name,
            "created_at": event.created_at,
            "source": event.source,
            "payload": event.payload,
        })

        message = mask_sensitive_data(message)

        async with self._lock:
            clients = tuple(self.clients)

        if clients:
            await asyncio.gather(
                *(self._send(client, message) for client in clients)
            )

    async def _send(self, client: WebSocket, message: dict) -> None:
        try:
            await client.send_json(message)
        except Exception:
            self.logger.exception("WebSocket event delivery failed")
            await self.disconnect(client)
