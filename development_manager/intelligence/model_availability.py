from __future__ import annotations

import math
import time
from dataclasses import dataclass
from enum import StrEnum
from threading import RLock

from development_manager.intelligence.model_catalog import ModelCatalog
from development_manager.intelligence.model_registry import (
    ModelBinding,
    ModelRegistry,
    ModelRegistryError,
)


class ModelAvailabilityState(StrEnum):
    DISABLED = "disabled"
    UNBOUND = "unbound"
    UNKNOWN = "unknown"
    READY = "ready"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class ModelAvailability:
    model_id: str
    state: ModelAvailabilityState
    checked_at: float | None = None

    @property
    def available(self) -> bool:
        return self.state == ModelAvailabilityState.READY


@dataclass(frozen=True, slots=True)
class _Observation:
    binding: ModelBinding
    status: ModelAvailability


class ModelAvailabilityMonitor:
    def __init__(
        self,
        catalog: ModelCatalog,
        registry: ModelRegistry,
        *,
        ttl: float = 60.0,
        clock=time.monotonic,
    ) -> None:
        if not isinstance(catalog, ModelCatalog):
            raise TypeError("Expected ModelCatalog")

        if not isinstance(registry, ModelRegistry):
            raise TypeError("Expected ModelRegistry")

        if (
            isinstance(ttl, bool)
            or not isinstance(ttl, (int, float))
            or not math.isfinite(ttl)
            or ttl <= 0
        ):
            raise ValueError("Invalid availability TTL")

        if not callable(clock):
            raise TypeError("Clock must be callable")

        self._catalog = catalog
        self._registry = registry
        self._ttl = ttl
        self._clock = clock
        self._observations: dict[str, _Observation] = {}
        self._lock = RLock()

    def get_status(self, model_id: str) -> ModelAvailability:
        with self._lock:
            spec = self._catalog.get(model_id)

            if not spec.enabled:
                self._observations.pop(model_id, None)
                return ModelAvailability(
                    model_id, ModelAvailabilityState.DISABLED
                )

            try:
                binding = self._registry.get(model_id)
            except ModelRegistryError:
                self._observations.pop(model_id, None)
                return ModelAvailability(
                    model_id, ModelAvailabilityState.UNBOUND
                )
            observation = self._observations.get(model_id)

            if observation is not None:
                checked_at = observation.status.checked_at

                if (
                    observation.binding is binding
                    and checked_at is not None
                    and 0 <= self._clock() - checked_at < self._ttl
                ):
                    return observation.status

                self._observations.pop(model_id, None)

            return ModelAvailability(
                model_id, ModelAvailabilityState.UNKNOWN
            )

    def record_check(
        self,
        binding: ModelBinding,
        available: bool,
    ) -> ModelAvailability:
        if not isinstance(binding, ModelBinding):
            raise TypeError("Expected ModelBinding")

        if type(available) is not bool:
            raise TypeError("Availability must be boolean")

        model_id = binding.spec.model_id

        with self._lock:
            spec = self._catalog.get(model_id)

            if not spec.enabled:
                raise ValueError("Model is disabled")

            current = self._registry.get(model_id)

            if current is not binding:
                raise ValueError("Model binding has changed")

            status = ModelAvailability(
                model_id=model_id,
                state=(
                    ModelAvailabilityState.READY
                    if available
                    else ModelAvailabilityState.UNAVAILABLE
                ),
                checked_at=self._clock(),
            )

            self._observations[model_id] = _Observation(
                binding=binding,
                status=status,
            )

            return status

    def list_statuses(self) -> tuple[ModelAvailability, ...]:
        return tuple(
            self.get_status(spec.model_id)
            for spec in self._catalog.list_models()
        )

    def ready_models(self) -> tuple[str, ...]:
        return tuple(
            status.model_id
            for status in self.list_statuses()
            if status.available
        )
