from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from asyncio import CancelledError, Lock

from development_manager.core.contracts import (
    ComponentMetadata,
    ComponentState,
    HealthStatus,
)
from development_manager.core.exceptions import ComponentError


class BaseComponent(ABC):
    def __init__(
        self,
        metadata: ComponentMetadata,
        logger: logging.Logger | None = None,
    ) -> None:
        self._metadata = metadata
        self._state = ComponentState.CREATED
        self._logger = logger or logging.getLogger(
            f"development_manager.{metadata.name}"
        )
        self._lifecycle_lock = Lock()
        self._rollback_cleaned = False

    @property
    def metadata(self) -> ComponentMetadata:
        return self._metadata

    @property
    def state(self) -> ComponentState:
        return self._state

    @property
    def logger(self) -> logging.Logger:
        return self._logger
    
    async def initialize(self) -> None:
        async with self._lifecycle_lock:
            if self._state in {
                ComponentState.READY,
                ComponentState.RUNNING,
            }:
                return

            if self._state == ComponentState.FAILED:
                raise ComponentError(
                    f"{self._metadata.name} is in FAILED state"
                )

            self._state = ComponentState.INITIALIZING
            self._logger.info("Initializing component")

            try:
                await self.on_initialize()
                self._state = ComponentState.READY
                self._logger.info("Component initialized")

            except CancelledError:
                self._state = ComponentState.FAILED
                raise

            except Exception as exc:
                self._state = ComponentState.FAILED
                self._logger.exception("Component initialization failed")
                raise ComponentError(
                    f"Failed to initialize {self._metadata.name}"
                ) from exc

    async def start(self) -> None:
        async with self._lifecycle_lock:
            if self._state == ComponentState.RUNNING:
                return

            if self._state != ComponentState.READY:
                raise ComponentError(
                    f"Cannot start {self._metadata.name}: "
                    f"current state is {self._state.value}"
                )

            self._logger.info("Starting component")

            try:
                await self.on_start()
                self._state = ComponentState.RUNNING
                self._logger.info("Component started")

            except CancelledError:
                self._state = ComponentState.FAILED
                raise

            except Exception as exc:
                self._state = ComponentState.FAILED
                self._logger.exception("Component startup failed")
                raise ComponentError(
                    f"Failed to start {self._metadata.name}"
                ) from exc

    async def stop(self) -> None:
        await self._stop(preserve_failed=False)

    async def rollback(self) -> None:
        await self._stop(preserve_failed=True)

    async def _stop(self, *, preserve_failed: bool) -> None:
        async with self._lifecycle_lock:
            if self._state in {
                ComponentState.CREATED,
                ComponentState.STOPPED,
            }:
                return

            previous_state = self._state

            if (
                preserve_failed
                and previous_state == ComponentState.FAILED
                and self._rollback_cleaned
            ):
                return

            self._state = ComponentState.STOPPING
            self._logger.info("Stopping component")

            try:
                if previous_state in {
                    ComponentState.READY,
                    ComponentState.RUNNING,
                }:
                    try:
                        await self._before_stop()
                    except CancelledError:
                        self._state = previous_state
                        raise

                if preserve_failed:
                    await self.on_rollback()
                elif self._rollback_cleaned:
                    await self._recover_after_rollback()
                else:
                    await self.on_stop()

                if (
                    preserve_failed
                    and previous_state == ComponentState.FAILED
                ):
                    self._rollback_cleaned = True
                    self._state = ComponentState.FAILED
                    self._logger.info(
                        "Rollback completed; FAILED state preserved"
                    )
                else:
                    self._rollback_cleaned = False
                    self._state = ComponentState.STOPPED
                    self._logger.info("Component stopped")

            except CancelledError:
                if self._state == ComponentState.STOPPING:
                    self._state = ComponentState.FAILED
                raise

            except Exception as exc:
                self._state = ComponentState.FAILED
                self._logger.exception("Component shutdown failed")
                raise ComponentError(
                    f"Failed to stop {self._metadata.name}"
                ) from exc

    async def health_check(self) -> HealthStatus:
        healthy = self._state in {
            ComponentState.READY,
            ComponentState.RUNNING,
        }

        return HealthStatus(
            healthy=healthy,
            state=self._state,
            message=(
                "Component operational"
                if healthy
                else f"Component state: {self._state.value}"
            ),
        )

    async def on_rollback(self) -> None:
        await self.on_stop()

    async def _recover_after_rollback(self) -> None:
        return None

    async def _before_stop(self) -> None:
        return None

    @abstractmethod
    async def on_initialize(self) -> None:
        """Prepare component resources."""

    @abstractmethod
    async def on_start(self) -> None:
        """Start component operations."""

    @abstractmethod
    async def on_stop(self) -> None:
        """Release component resources."""
