from __future__ import annotations

from dataclasses import dataclass

from development_manager.intelligence.model_catalog import (
    ModelCatalog,
    ModelSpec,
    ModelCapability,
    ModelExecutionMode,
)
from development_manager.intelligence.model_availability import (
    ModelAvailabilityMonitor,
)
from development_manager.intelligence.resource_detection import (
    ResourceSnapshot,
)


@dataclass(frozen=True, slots=True)
class ModelSelectionRequest:
    capability: ModelCapability
    context_tokens: int = 1
    allowed_modes: tuple[ModelExecutionMode, ...] = (
        ModelExecutionMode.LOCAL,
    )

    def __post_init__(self):
        if not isinstance(self.capability, ModelCapability):
            raise ValueError("Invalid model capability")

        if type(self.context_tokens) is not int or self.context_tokens < 1:
            raise ValueError("Invalid context size")

        if (
            not isinstance(self.allowed_modes, tuple)
            or not self.allowed_modes
            or any(
                not isinstance(mode, ModelExecutionMode)
                for mode in self.allowed_modes
            )
            or len(set(self.allowed_modes)) != len(self.allowed_modes)
        ):
            raise ValueError("Invalid execution modes")


@dataclass(frozen=True, slots=True)
class ModelSelection:
    spec: ModelSpec
    gpu_index: int | None = None

    @property
    def model_id(self) -> str:
        return self.spec.model_id


class ModelSelector:
    def __init__(
        self,
        catalog: ModelCatalog,
        availability: ModelAvailabilityMonitor,
        *,
        cpu_only_models: frozenset[str] = frozenset(),
    ) -> None:
        self._catalog = catalog
        self._availability = availability
        self._cpu_only_models = frozenset(cpu_only_models)

    def select(
        self,
        request: ModelSelectionRequest,
        resources: ResourceSnapshot,
    ) -> ModelSelection | None:
        for mode in request.allowed_modes:
            candidates = self._catalog.list_models(
                mode=mode,
                capability=request.capability,
                enabled_only=True,
            )

            for spec in candidates:
                if (
                    spec.context_window is None
                    or spec.context_window < request.context_tokens
                ):
                    continue

                if not self._availability.get_status(spec.model_id).available:
                    continue

                if mode != ModelExecutionMode.LOCAL:
                    return ModelSelection(spec)

                if spec.ram_mb is None:
                    continue

                if resources.ram_available_mb < spec.ram_mb + 1024:
                    continue

                if spec.vram_mb is None:
                    if spec.model_id in self._cpu_only_models:
                        return ModelSelection(spec)
                    continue

                suitable = [
                    gpu for gpu in resources.gpus or ()
                    if gpu.free_vram_mb >= spec.vram_mb + 512
                ]

                if suitable:
                    gpu = max(
                        suitable,
                        key=lambda item: (
                            item.free_vram_mb,
                            -item.index,
                        ),
                    )

                    return ModelSelection(spec, gpu.index)

        return None
