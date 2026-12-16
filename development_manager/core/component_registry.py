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

    async def initialize_all(self) -> None:
        async with self._lifecycle_lock:
            initialized: list[BaseComponent] = []

            try:
                for component in self._components.values():
                    await component.initialize()
                    initialized.append(component)

            except Exception as exc:
                self._logger.exception(
                    "Component initialization sequence failed"
                )

                for component in reversed(initialized):
                    try:
                        await component.stop()
                    except Exception:
                        self._logger.exception(
                            "Initialization rollback failed: %s",
                            component.metadata.name,
                        )

                raise ComponentError(
                    "Failed to initialize registered components"
                ) from exc

    async def start_all(self) -> None:
        async with self._lifecycle_lock:
            started: list[BaseComponent] = []

            try:
                for component in self._components.values():
                    await component.start()
                    started.append(component)

            except Exception as exc:
                self._logger.exception(
                    "Component startup sequence failed"
                )

                for component in reversed(started):
                    try:
                        await component.stop()
                    except Exception:
                        self._logger.exception(
                            "Startup rollback failed: %s",
                            component.metadata.name,
                        )

                raise ComponentError(
                    "Failed to start registered components"
                ) from exc

    async def stop_all(self) -> None:
        async with self._lifecycle_lock:
            errors: list[str] = []

            for component in reversed(
                tuple(self._components.values())
            ):
                try:
                    await component.stop()
                except Exception as exc:
                    errors.append(component.metadata.name)
                    self._logger.exception(
                        "Failed to stop component: %s",
                        component.metadata.name,
                    )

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
