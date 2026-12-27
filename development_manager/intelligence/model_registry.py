from __future__ import annotations

from dataclasses import dataclass
from threading import RLock

from development_manager.intelligence.model_adapter import (
    ModelAdapter,
)

from development_manager.intelligence.model_catalog import (
    ModelCatalog,
    ModelSpec,
)


class ModelRegistryError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ModelBinding:
    spec: ModelSpec
    adapter: ModelAdapter


class ModelRegistry:
    def __init__(self, catalog: ModelCatalog):
        if not isinstance(catalog, ModelCatalog):
            raise ModelRegistryError(
                "Expected ModelCatalog"
            )

        self._catalog = catalog
        self._bindings: dict[str, ModelBinding] = {}
        self._lock = RLock()

    def bind(
        self,
        model_id: str,
        adapter: ModelAdapter,
    ) -> ModelBinding:
        if not isinstance(adapter, ModelAdapter):
            raise ModelRegistryError(
                "Expected ModelAdapter"
            )

        with self._lock:
            spec = self._catalog.get(model_id)

            if not spec.enabled:
                raise ModelRegistryError(
                    "Model is disabled"
                )

            if model_id in self._bindings:
                raise ModelRegistryError(
                    "Model already bound"
                )

            adapter_model = getattr(
                adapter,
                "model",
                adapter.name,
            )

            if adapter_model != spec.model:
                raise ModelRegistryError(
                    "Adapter model does not match catalog"
                )

            binding = ModelBinding(
                spec=spec,
                adapter=adapter,
            )

            self._bindings[model_id] = binding

            return binding

    def get(self, model_id: str) -> ModelBinding:
        with self._lock:
            binding = self._bindings.get(model_id)

            if binding is None:
                raise ModelRegistryError(
                    f"Model is not bound: {model_id}"
                )

            return binding

    def is_bound(self, model_id: str) -> bool:
        with self._lock:
            return model_id in self._bindings

    def unbind(self, model_id: str) -> ModelBinding:
        with self._lock:
            binding = self.get(model_id)

            del self._bindings[model_id]

            return binding

    def list_bindings(self) -> tuple[ModelBinding, ...]:
        with self._lock:
            return tuple(
                self._bindings[key]
                for key in sorted(self._bindings)
            )

    def count(self) -> int:
        with self._lock:
            return len(self._bindings)
