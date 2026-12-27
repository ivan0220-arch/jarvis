
from __future__ import annotations

import asyncio
import inspect
import logging
import math
from collections import defaultdict
from contextvars import ContextVar
from collections.abc import Awaitable, Callable
from uuid import uuid4

from development_manager.core.events import Event, EventSubscription
from development_manager.core.exceptions import ComponentError
from development_manager.core.event_history import EventHistory


EventHandler = Callable[[Event], Awaitable[None] | None]


class EventBus:
    def __init__(
        self,
        logger: logging.Logger | None = None,
        handler_timeout_seconds: float = 30.0,
        max_concurrent_handlers: int = 20,
    ) -> None:
        if (
            isinstance(handler_timeout_seconds, bool)
            or not isinstance(handler_timeout_seconds, (int, float))
        ):
            raise ComponentError("Invalid handler timeout")

        try:
            handler_timeout_seconds = float(
                handler_timeout_seconds
            )
        except (OverflowError, ValueError):
            raise ComponentError("Invalid handler timeout") from None

        if (
            not math.isfinite(handler_timeout_seconds)
            or handler_timeout_seconds <= 0
        ):
            raise ComponentError(
                "Handler timeout must be a positive finite number"
            )

        if (
            type(max_concurrent_handlers) is not int
            or max_concurrent_handlers <= 0
        ):
            raise ComponentError(
                "Maximum concurrent handlers must be a positive integer"
            )

        self._event_history: EventHistory | None = None
        self._handlers: dict[str, dict[str, EventHandler]] = defaultdict(dict)
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max_concurrent_handlers)
        self._publish_context = ContextVar(
            "event_bus_publish_context",
            default=None,
        )

        self._handler_timeout_seconds = handler_timeout_seconds
        self._max_concurrent_handlers = max_concurrent_handlers

        self._successful_calls = 0
        self._failed_calls = 0
        self._timeout_calls = 0
        self._cancelled_calls = 0
        self._active_handlers = 0
        self._peak_active_handlers = 0

        self._logger = logger or logging.getLogger(
            "development_manager.event_bus"
        )

    @property
    def event_history(self) -> EventHistory | None:
        return self._event_history

    def bind_history(self, history: EventHistory) -> None:
        if not isinstance(history, EventHistory):
            raise ComponentError("Expected EventHistory instance")

        if (
            self._event_history is not None
            and self._event_history is not history
        ):
            raise ComponentError("EventBus already has a different history")

        self._event_history = history

    @property
    def stats(self) -> dict[str, int]:
        return {
            "successful_calls": self._successful_calls,
            "failed_calls": self._failed_calls,
            "timeout_calls": self._timeout_calls,
            "cancelled_calls": self._cancelled_calls,
            "active_handlers": self._active_handlers,
            "peak_active_handlers": self._peak_active_handlers,
        }

    @staticmethod
    def _validate_event_name(event_name: str) -> None:
        if not isinstance(event_name, str) or not event_name.strip():
            raise ComponentError("Event name must be a non-empty string")

    async def subscribe(
        self,
        event_name: str,
        handler: EventHandler,
    ) -> EventSubscription:
        self._validate_event_name(event_name)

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
        if not isinstance(subscription, EventSubscription):
            raise ComponentError("Invalid event subscription")

        self._validate_event_name(subscription.event_name)

        if (
            not isinstance(subscription.subscription_id, str)
            or not subscription.subscription_id.strip()
        ):
            raise ComponentError("Invalid subscription ID")

        async with self._lock:
            handlers = self._handlers.get(subscription.event_name)

            if handlers is None:
                return False

            removed = handlers.pop(subscription.subscription_id, None)

            if not handlers:
                self._handlers.pop(subscription.event_name, None)

        return removed is not None

    @staticmethod
    async def _run_sync_handler(
        handler: EventHandler,
        event: Event,
    ):
        worker = asyncio.create_task(
            asyncio.to_thread(handler, event)
        )

        try:
            return await asyncio.shield(worker)

        except asyncio.CancelledError:
            while not worker.done():
                try:
                    await asyncio.shield(worker)

                except asyncio.CancelledError:
                    continue

                except Exception:
                    break

            if not worker.cancelled():
                try:
                    result = worker.result()

                    if inspect.iscoroutine(result):
                        result.close()

                except Exception:
                    pass

            raise

    async def publish(self, event: Event) -> int:
        if not isinstance(event, Event):
            raise ComponentError("Expected Event instance")

        self._validate_event_name(event.name)

        context = self._publish_context.get()
        chain: tuple[str, ...] = ()
        nested = False

        if context is not None:
            owner, previous_chain = context

            if owner is not None and not owner.done():
                if owner is not asyncio.current_task():
                    raise ComponentError(
                        "Parallel nested publication is not allowed"
                    )

                nested = True
                chain = previous_chain

        if event.name in chain:
            raise ComponentError(
                f"Recursive event publication: {event.name}"
            )

        if len(chain) >= 16:
            raise ComponentError(
                "Maximum nested publication depth exceeded"
            )

        current_chain = chain + (event.name,)

        async with self._lock:
            if self._event_history is not None:
                self._event_history.add(event)

            handlers = tuple(
                self._handlers.get(event.name, {}).values()
            )

        self._logger.debug(
            "Publishing event '%s' to %d handlers",
            event.name,
            len(handlers),
        )

        async def invoke(handler: EventHandler) -> None:
            context_token = self._publish_context.set(
                (asyncio.current_task(), current_chain)
            )

            try:
                if (
                    inspect.iscoroutinefunction(handler)
                    or inspect.iscoroutinefunction(
                        getattr(handler, "__call__", None)
                    )
                ):
                    result = handler(event)
                else:
                    result = await self._run_sync_handler(
                        handler,
                        event,
                    )

                if inspect.isawaitable(result):
                    await result

            finally:
                self._publish_context.reset(context_token)

        async def run_handler(handler: EventHandler) -> None:
            timer = asyncio.timeout(
                self._handler_timeout_seconds
            )

            try:
                async with timer:
                    await asyncio.create_task(invoke(handler))

                task = asyncio.current_task()

                if task is not None and task.cancelling():
                    raise asyncio.CancelledError()

                if timer.expired():
                    raise TimeoutError(
                        "Event handler deadline exceeded"
                    )

                self._successful_calls += 1

            except asyncio.CancelledError:
                self._cancelled_calls += 1

                task = asyncio.current_task()

                if task is not None and task.cancelling():
                    raise

                self._failed_calls += 1

                self._logger.warning(
                    "Event handler cancelled: %s",
                    event.name,
                )

            except Exception:
                self._failed_calls += 1

                if timer.expired():
                    self._timeout_calls += 1

                    self._logger.error(
                        "Event handler timed out after %.2f seconds: %s",
                        self._handler_timeout_seconds,
                        event.name,
                    )
                else:
                    self._logger.exception(
                        "Event handler failed for '%s'",
                        event.name,
                    )

        async def execute(handler: EventHandler) -> None:
            async with self._semaphore:
                self._active_handlers += 1

                self._peak_active_handlers = max(
                    self._peak_active_handlers,
                    self._active_handlers,
                )

                try:
                    await run_handler(handler)

                finally:
                    self._active_handlers -= 1

        if nested:
            for handler in handlers:
                await run_handler(handler)

        elif handlers:
            await asyncio.gather(
                *(execute(handler) for handler in handlers)
            )

        return len(handlers)

    async def handler_count(self, event_name: str) -> int:
        self._validate_event_name(event_name)

        async with self._lock:
            return len(self._handlers.get(event_name, {}))

    async def clear(self) -> None:
        async with self._lock:
            self._handlers.clear()
