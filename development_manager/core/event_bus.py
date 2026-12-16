
from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from uuid import uuid4

from development_manager.core.events import Event, EventSubscription
from development_manager.core.exceptions import ComponentError


EventHandler = Callable[[Event], Awaitable[None] | None]


class EventBus:
    def __init__(
        self,
        logger: logging.Logger | None = None,
        handler_timeout_seconds: float = 30.0,
        max_concurrent_handlers: int = 20,
    ) -> None:
        if handler_timeout_seconds <= 0:
            raise ComponentError(
                "Handler timeout must be greater than zero"
            )

        if max_concurrent_handlers <= 0:
            raise ComponentError(
                "Maximum concurrent handlers must be greater than zero"
            )

        self._handlers: dict[str, dict[str, EventHandler]] = defaultdict(dict)
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max_concurrent_handlers)

        self._handler_timeout_seconds = handler_timeout_seconds
        self._max_concurrent_handlers = max_concurrent_handlers

        self._successful_calls = 0
        self._failed_calls = 0
        self._timeout_calls = 0
        self._active_handlers = 0
        self._peak_active_handlers = 0

        self._logger = logger or logging.getLogger(
            "development_manager.event_bus"
        )

    @property
    def stats(self) -> dict[str, int]:
        return {
            "successful_calls": self._successful_calls,
            "failed_calls": self._failed_calls,
            "timeout_calls": self._timeout_calls,
            "active_handlers": self._active_handlers,
            "peak_active_handlers": self._peak_active_handlers,
        }

    async def subscribe(
        self,
        event_name: str,
        handler: EventHandler,
    ) -> EventSubscription:
        if not isinstance(event_name, str) or not event_name.strip():
            raise ComponentError("Event name cannot be empty")

        if not callable(handler):
            raise ComponentError("Event handler must be callable")

        async with self._lock:
            handlers = self._handlers[event_name]

            if any(existing == handler for existing in handlers.values()):
                raise ComponentError(
                    f"Handler already subscribed to '{event_name}'"
                )

            subscription_id = str(uuid4())
            handlers[subscription_id] = handler

        self._logger.debug("Subscribed to event: %s", event_name)

        return EventSubscription(
            event_name=event_name,
            subscription_id=subscription_id,
        )

    async def unsubscribe(
        self,
        subscription: EventSubscription,
    ) -> bool:
        async with self._lock:
            handlers = self._handlers.get(subscription.event_name)

            if handlers is None:
                return False

            removed = handlers.pop(subscription.subscription_id, None)

            if not handlers:
                self._handlers.pop(subscription.event_name, None)

        return removed is not None

    async def publish(self, event: Event) -> int:
        async with self._lock:
            handlers = tuple(
                self._handlers.get(event.name, {}).values()
            )

        self._logger.debug(
            "Publishing event '%s' to %d handlers",
            event.name,
            len(handlers),
        )

        async def execute(handler: EventHandler) -> None:
            async with self._semaphore:
                self._active_handlers += 1
                self._peak_active_handlers = max(
                    self._peak_active_handlers,
                    self._active_handlers,
                )

                try:
                    result = handler(event)

                    if inspect.isawaitable(result):
                        await asyncio.wait_for(
                            result,
                            timeout=self._handler_timeout_seconds,
                        )

                    self._successful_calls += 1

                except asyncio.TimeoutError:
                    self._timeout_calls += 1
                    self._failed_calls += 1

                    self._logger.error(
                        "Event handler timed out after %.2f seconds: %s",
                        self._handler_timeout_seconds,
                        event.name,
                    )

                except Exception:
                    self._failed_calls += 1

                    self._logger.exception(
                        "Event handler failed for '%s'",
                        event.name,
                    )

                finally:
                    self._active_handlers -= 1

        if handlers:
            await asyncio.gather(
                *(execute(handler) for handler in handlers)
            )

        return len(handlers)

    async def handler_count(self, event_name: str) -> int:
        async with self._lock:
            return len(self._handlers.get(event_name, {}))

    async def clear(self) -> None:
        async with self._lock:
            self._handlers.clear()
