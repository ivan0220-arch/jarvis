
from __future__ import annotations

import asyncio
import logging
import math

from fastapi import WebSocket
from fastapi.encoders import jsonable_encoder

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event, EventSubscription
from development_manager.core.event_types import EventType
from development_manager.core.secret_masker import mask_sensitive_data


class WebSocketManager:
    def __init__(
        self,
        event_bus: EventBus,
        send_timeout: float = 5.0,
    ) -> None:
        if (
            isinstance(send_timeout, bool)
            or not isinstance(send_timeout, (int, float))
            or not math.isfinite(send_timeout)
            or send_timeout <= 0
        ):
            raise ValueError("Invalid WebSocket timeout")

        self.event_bus = event_bus
        self.clients: set[WebSocket] = set()
        self.subscriptions: list[EventSubscription] = []

        self._lock = asyncio.Lock()
        self._lifecycle_lock = asyncio.Lock()
        self._send_locks: dict[WebSocket, asyncio.Lock] = {}

        self._send_timeout = float(send_timeout)
        self._started = False
        self._accepting = True
        self._generation = 0

        self.logger = logging.getLogger("jarvis.websocket")

    async def start(self) -> None:
        async with self._lifecycle_lock:
            if self._started:
                return

            try:
                if self.subscriptions:
                    await self._unsubscribe_all()

                for event_type in EventType:
                    subscription = await self.event_bus.subscribe(
                        event_type.value,
                        self.broadcast,
                    )
                    self.subscriptions.append(subscription)

                async with self._lock:
                    self._started = True
                    self._accepting = True

            except (Exception, asyncio.CancelledError):
                try:
                    await self._stop_locked()
                except (Exception, asyncio.CancelledError):
                    self.logger.exception(
                        "WebSocket startup rollback failed"
                    )

                raise

    async def _unsubscribe_all(self) -> None:
        errors = []

        for subscription in tuple(self.subscriptions):
            try:
                await self.event_bus.unsubscribe(subscription)

            except Exception as exc:
                errors.append(exc)
                self.logger.exception(
                    "WebSocket unsubscribe failed"
                )

            else:
                self.subscriptions.remove(subscription)

        if errors:
            raise RuntimeError(
                "WebSocket subscription cleanup failed"
            ) from errors[0]

    async def stop(self) -> None:
        async with self._lifecycle_lock:
            await self._stop_locked()

    async def _stop_locked(self) -> None:
        async with self._lock:
            self._started = False
            self._accepting = False
            self._generation += 1

            clients = [
                (
                    client,
                    self._send_locks.setdefault(
                        client, asyncio.Lock()
                    ),
                )
                for client in self.clients
            ]

            self.clients.clear()
            self._send_locks.clear()

        try:
            await self._unsubscribe_all()

        finally:
            if clients:
                await asyncio.gather(
                    *(
                        self._close_serialized(client, lock)
                        for client, lock in clients
                    )
                )

    async def _close(self, client: WebSocket) -> None:
        try:
            async with asyncio.timeout(self._send_timeout):
                await client.close()

        except Exception:
            self.logger.debug(
                "WebSocket client close failed",
                exc_info=True,
            )

    async def _close_serialized(
        self,
        client: WebSocket,
        lock: asyncio.Lock,
    ) -> None:
        async with lock:
            await self._close(client)

    async def connect(self, websocket: WebSocket) -> bool:
        async with self._lock:
            generation = self._generation
            accepting = self._accepting

        if not accepting:
            await self._close(websocket)
            return False

        try:
            async with asyncio.timeout(self._send_timeout):
                await websocket.accept()

        except Exception:
            self.logger.debug(
                "WebSocket connection failed",
                exc_info=True,
            )
            await self._close(websocket)
            return False

        async with self._lock:
            if (
                self._accepting
                and generation == self._generation
            ):
                self.clients.add(websocket)
                self._send_locks.setdefault(
                    websocket, asyncio.Lock()
                )
                return True

        await self._close(websocket)
        return False

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self.clients.discard(websocket)
            self._send_locks.pop(websocket, None)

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
            clients = [
                (
                    client,
                    self._send_locks.setdefault(
                        client, asyncio.Lock()
                    ),
                )
                for client in self.clients
            ]

        if clients:
            await asyncio.gather(
                *(
                    self._send(client, message, lock)
                    for client, lock in clients
                )
            )

    async def _send(
        self,
        client: WebSocket,
        message: dict,
        lock: asyncio.Lock,
    ) -> None:
        async with lock:
            async with self._lock:
                if (
                    client not in self.clients
                    or self._send_locks.get(client) is not lock
                ):
                    return

            try:
                async with asyncio.timeout(self._send_timeout):
                    await client.send_json(message)

            except Exception:
                self.logger.warning(
                    "WebSocket event delivery failed",
                    exc_info=True,
                )

                async with self._lock:
                    if self._send_locks.get(client) is not lock:
                        return

                    self.clients.discard(client)
                    self._send_locks.pop(client, None)

                await self._close(client)
