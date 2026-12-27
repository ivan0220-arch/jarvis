from __future__ import annotations

import asyncio

from abc import ABC, abstractmethod
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum

from development_manager.intelligence.model_adapter import ModelAdapter
from development_manager.intelligence.model_catalog import (
    ModelCatalog, ModelSpec, ModelExecutionMode,
)
from development_manager.intelligence.model_selection import ModelSelection


class ModelRuntimeError(RuntimeError):
    pass


class ModelRuntimeState(StrEnum):
    UNLOADED = "unloaded"
    LOADING = "loading"
    LOADED = "loaded"
    UNLOADING = "unloading"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ModelRuntimeStatus:
    model_id: str
    state: ModelRuntimeState
    gpu_index: int | None = None


class ModelRuntimeBackend(ABC):
    @abstractmethod
    async def load(
        self, spec: ModelSpec, gpu_index: int | None,
    ) -> ModelAdapter:
        ...

    @abstractmethod
    async def unload(
        self, spec: ModelSpec, gpu_index: int | None,
    ) -> None:
        ...


class ModelRuntimeManager:
    def __init__(
        self,
        catalog: ModelCatalog,
        backend: ModelRuntimeBackend,
    ) -> None:
        self._catalog = catalog
        self._backend = backend
        self._statuses = {}
        self._adapters = {}
        self._leases = {}
        self._lock = asyncio.Lock()

    def get_status(self, model_id: str) -> ModelRuntimeStatus:
        self._catalog.get(model_id)

        return self._statuses.get(
            model_id,
            ModelRuntimeStatus(
                model_id, ModelRuntimeState.UNLOADED
            ),
        )

    def _set_state(self, model_id, state, gpu_index=None):
        status = ModelRuntimeStatus(
            model_id, state, gpu_index
        )
        self._statuses[model_id] = status
        return status

    def validate_selection(self, selection: ModelSelection) -> ModelSpec:
        if not isinstance(selection, ModelSelection):
            raise ModelRuntimeError("Invalid selection")

        spec = self._catalog.get(selection.model_id)
        gpu = selection.gpu_index

        if (
            spec != selection.spec
            or not spec.enabled
            or spec.mode != ModelExecutionMode.LOCAL
        ):
            raise ModelRuntimeError("Invalid local model selection")

        if gpu is not None and (type(gpu) is not int or gpu < 0):
            raise ModelRuntimeError("Invalid GPU index")

        if (spec.vram_mb is None) != (gpu is None):
            raise ModelRuntimeError("Invalid model placement")

        return spec

    async def load(
        self, selection: ModelSelection,
    ) -> ModelRuntimeStatus:
        spec = self.validate_selection(selection)
        mid = spec.model_id
        gpu = selection.gpu_index

        async with self._lock:
            current = self.get_status(mid)

            if current.state == ModelRuntimeState.LOADED:
                if current.gpu_index != gpu:
                    raise ModelRuntimeError("Model placement conflict")
                return current

            if current.state != ModelRuntimeState.UNLOADED:
                raise ModelRuntimeError("Model cleanup required")

            self._set_state(mid, ModelRuntimeState.LOADING, gpu)

            try:
                adapter = await self._backend.load(spec, gpu)

                if not isinstance(adapter, ModelAdapter):
                    raise ModelRuntimeError("Invalid backend adapter")

                if getattr(adapter, "model", adapter.name) != spec.model:
                    raise ModelRuntimeError("Backend model mismatch")

            except asyncio.CancelledError:
                self._set_state(mid, ModelRuntimeState.FAILED, gpu)
                raise

            except Exception:
                self._set_state(mid, ModelRuntimeState.FAILED, gpu)
                raise ModelRuntimeError("Model loading failed") from None

            self._adapters[mid] = adapter

            return self._set_state(
                mid, ModelRuntimeState.LOADED, gpu
            )

    async def unload(self, model_id: str) -> ModelRuntimeStatus:
        spec = self._catalog.get(model_id)

        async with self._lock:
            current = self.get_status(model_id)

            if current.state == ModelRuntimeState.UNLOADED:
                return current

            if self._leases.get(model_id, 0):
                raise ModelRuntimeError("Model is in use")

            gpu = current.gpu_index

            self._adapters.pop(model_id, None)

            self._set_state(
                model_id, ModelRuntimeState.UNLOADING, gpu
            )

            try:
                await self._backend.unload(spec, gpu)

            except asyncio.CancelledError:
                self._set_state(
                    model_id, ModelRuntimeState.FAILED, gpu
                )
                raise

            except Exception:
                self._set_state(
                    model_id, ModelRuntimeState.FAILED, gpu
                )
                raise ModelRuntimeError("Model unloading failed") from None

            return self._set_state(
                model_id, ModelRuntimeState.UNLOADED
            )

    def active_leases(self, model_id: str) -> int:
        self._catalog.get(model_id)
        return self._leases.get(model_id, 0)

    @asynccontextmanager
    async def acquire(self, model_id: str):
        async with self._lock:
            if self.get_status(model_id).state != ModelRuntimeState.LOADED:
                raise ModelRuntimeError("Model is not loaded")

            adapter = self._adapters[model_id]

            self._leases[model_id] = (
                self._leases.get(model_id, 0) + 1
            )

        try:
            yield adapter

        finally:
            remaining = self._leases[model_id] - 1

            if remaining:
                self._leases[model_id] = remaining
            else:
                self._leases.pop(model_id, None)
