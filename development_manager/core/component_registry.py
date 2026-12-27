from __future__ import annotations

import asyncio
import logging

from development_manager.core.base_component import BaseComponent
from development_manager.core.exceptions import ComponentError
from development_manager.core.contracts import HealthStatus


class ComponentRegistry:
    def __init__(
        self,
        logger: logging.Logger | None = None,
    ) -> None:
        self._components: dict[str, BaseComponent] = {}
        self._logger = logger or logging.getLogger(
            "development_manager.component_registry"
        )
        self._lifecycle_lock = asyncio.Lock()

    def register(self, component: BaseComponent) -> None:
        name = component.metadata.name

        if name in self._components:
            raise ComponentError(
                f"Component '{name}' is already registered"
            )

        self._components[name] = component
        self._logger.info("Component registered: %s", name)

    def get(self, name: str) -> BaseComponent:
        try:
            return self._components[name]
        except KeyError as exc:
            raise ComponentError(
                f"Component '{name}' is not registered"
            ) from exc

    def unregister(self, name: str) -> None:
        component = self.get(name)

        if component.state.value not in {"created", "stopped"}:
            raise ComponentError(
                f"Cannot unregister active component '{name}'"
            )

        del self._components[name]
        self._logger.info("Component unregistered: %s", name)

    @property
    def components(self) -> tuple[BaseComponent, ...]:
        return tuple(self._components.values())

    @property
    def component_names(self) -> tuple[str, ...]:
        return tuple(self._components.keys())

    async def _rollback_components(
        self,
        components: tuple[BaseComponent, ...],
        operation: str,
        preserve_failed: bool,
    ) -> None:
        for component in reversed(components):
            try:
                if preserve_failed:
                    await component.rollback()
                else:
                    await component.stop()
            except (Exception, asyncio.CancelledError):
                self._logger.exception(
                    "%s rollback failed: %s",
                    operation,
                    component.metadata.name,
                )

    async def initialize_all(self) -> None:
        async with self._lifecycle_lock:
            attempted: list[BaseComponent] = []

            try:
                for component in tuple(self._components.values()):
                    attempted.append(component)
                    await component.initialize()

            except (Exception, asyncio.CancelledError) as exc:
                self._logger.exception(
                    "Component initialization sequence failed"
                )

                await self._rollback_components(
                    tuple(attempted),
                    "Initialization",
                    preserve_failed=not isinstance(
                        exc, asyncio.CancelledError
                    ),
                )

                if isinstance(exc, asyncio.CancelledError):
                    raise

                raise ComponentError(
                    "Failed to initialize registered components"
                ) from exc

    async def start_all(self) -> None:
        async with self._lifecycle_lock:
            components = tuple(self._components.values())

            try:
                for component in components:
                    await component.start()

            except (Exception, asyncio.CancelledError) as exc:
                self._logger.exception(
                    "Component startup sequence failed"
                )

                await self._rollback_components(
                    components,
                    "Startup",
                    preserve_failed=not isinstance(
                        exc, asyncio.CancelledError
                    ),
                )

                if isinstance(exc, asyncio.CancelledError):
                    raise

                raise ComponentError(
                    "Failed to start registered components"
                ) from exc

    async def stop_all(
        self, *, preserve_failed: bool = False
    ) -> None:
        async with self._lifecycle_lock:
            errors: list[str] = []
            cancelled = None

            for component in reversed(
                tuple(self._components.values())
            ):
                try:
                    if preserve_failed:
                        await component.rollback()
                    else:
                        await component.stop()

                except asyncio.CancelledError as exc:
                    if cancelled is None:
                        cancelled = exc

                    self._logger.warning(
                        "Component shutdown cancelled: %s",
                        component.metadata.name,
                    )

                except Exception:
                    errors.append(component.metadata.name)

                    self._logger.exception(
                        "Failed to stop component: %s",
                        component.metadata.name,
                    )

            if cancelled is not None:
                raise cancelled

            if errors:
                raise ComponentError(
                    "Failed to stop components: "
                    + ", ".join(errors)
                )

    async def health_check_all(self) -> dict[str, HealthStatus]:
        results: dict[str, HealthStatus] = {}

        for name, component in self._components.items():
            results[name] = await component.health_check()

        return results
