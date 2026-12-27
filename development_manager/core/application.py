
from __future__ import annotations

import asyncio
import logging

from development_manager.core.component_registry import ComponentRegistry
from development_manager.core.event_bus import EventBus
from development_manager.core.event_history import EventHistory
from development_manager.core.events import Event
from development_manager.core.event_types import EventType
from development_manager.core.contracts import HealthStatus
from development_manager.core.exceptions import ComponentError
from development_manager.core.logging_config import setup_logging


class Application:
    def __init__(
        self,
        registry: ComponentRegistry | None = None,
        event_bus: EventBus | None = None,
        event_history: EventHistory | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.registry = registry or ComponentRegistry()
        self.event_bus = event_bus if event_bus is not None else EventBus()

        if event_history is not None:
            self.event_history = event_history
        elif self.event_bus.event_history is not None:
            self.event_history = self.event_bus.event_history
        else:
            self.event_history = EventHistory()

        self.event_bus.bind_history(self.event_history)
        self.logger = logger or logging.getLogger(
            "development_manager.application"
        )
        self._initialized = False
        self._running = False
        self._cleanup_required = False

    @property
    def initialized(self) -> bool:
        return self._initialized

    @property
    def running(self) -> bool:
        return self._running

    async def publish_event(self, event: Event) -> int:
        return await self.event_bus.publish(event)

    async def _publish_lifecycle_event(
        self,
        event_type: EventType,
        payload: dict | None = None,
    ) -> None:
        try:
            await self.publish_event(
                Event(
                    name=event_type.value,
                    payload=payload or {},
                    source="application",
                )
            )
        except Exception:
            self.logger.exception(
                "Failed to publish lifecycle event: %s",
                event_type.value,
            )

    async def initialize(self) -> None:
        if self._initialized:
            return

        setup_logging()
        self.logger.info("Initializing application")

        try:
            if self._cleanup_required:
                await self.registry.stop_all()
                self._cleanup_required = False

            self._cleanup_required = True
            await self.registry.initialize_all()

            self._initialized = True
            self.logger.info("Application initialized")

        except asyncio.CancelledError:
            self._initialized = False
            self._running = False
            raise

        except Exception as exc:
            self._initialized = False
            self._running = False
            self.logger.exception("Application initialization failed")

            await self._publish_lifecycle_event(
                EventType.APPLICATION_ERROR,
                {
                    "operation": "initialize",
                    "error": str(exc),
                },
            )

            raise ComponentError(
                "Application initialization failed"
            ) from exc

    async def _rollback_failed_start(
        self, *, preserve_failed: bool = False
    ) -> None:
        self._initialized = False
        self._running = False

        try:
            if preserve_failed:
                await self.registry.stop_all(preserve_failed=True)
            else:
                await self.registry.stop_all()

            self._cleanup_required = preserve_failed

        except (Exception, asyncio.CancelledError):
            self._cleanup_required = True
            self.logger.exception("Application startup rollback failed")

    async def start(self) -> None:
        if self._running:
            return

        if not self._initialized:
            await self.initialize()

        self.logger.info("Starting application")

        try:
            await self.registry.start_all()
            self._running = True

            await self._publish_lifecycle_event(
                EventType.APPLICATION_STARTED,
                {"status": "running"},
            )

            self.logger.info("Application started")

        except asyncio.CancelledError:
            await self._rollback_failed_start()
            raise

        except Exception as exc:
            self.logger.exception("Application startup failed")

            await self._rollback_failed_start(preserve_failed=True)

            await self._publish_lifecycle_event(
                EventType.APPLICATION_ERROR,
                {
                    "operation": "start",
                    "error": str(exc),
                },
            )

            raise ComponentError(
                "Application startup failed"
            ) from exc

    async def stop(self) -> None:
        if not (
            self._initialized
            or self._running
            or self._cleanup_required
        ):
            return

        self.logger.info("Stopping application")

        self._running = False
        self._initialized = False
        self._cleanup_required = True

        try:
            await self.registry.stop_all()
            self._cleanup_required = False

            await self._publish_lifecycle_event(
                EventType.APPLICATION_STOPPED,
                {"status": "stopped"},
            )

            self.logger.info("Application stopped")

        except Exception as exc:
            self.logger.exception("Application shutdown failed")

            await self._publish_lifecycle_event(
                EventType.APPLICATION_ERROR,
                {
                    "operation": "stop",
                    "error": str(exc),
                },
            )

            raise

    async def health_check(self) -> dict[str, HealthStatus]:
        return await self.registry.health_check_all()
