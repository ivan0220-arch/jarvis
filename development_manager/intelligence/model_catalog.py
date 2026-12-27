from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ModelExecutionMode(StrEnum):
    LOCAL = "local"
    CLOUD = "cloud"
    REMOTE = "remote"


class ModelCapability(StrEnum):
    CHAT = "chat"
    CODE = "code"
    ANALYSIS = "analysis"
    REVIEW = "review"
    VISION = "vision"
    REASONING = "reasoning"
    EMBEDDING = "embedding"


class ModelCatalogError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ModelSpec:
    provider: str
    model: str
    mode: ModelExecutionMode
    capabilities: frozenset[ModelCapability]
    context_window: int | None = None
    ram_mb: int | None = None
    vram_mb: int | None = None
    enabled: bool = True

    def __post_init__(self):
        if (
            not isinstance(self.provider, str)
            or not self.provider.strip()
        ):
            raise ModelCatalogError("Invalid provider")

        if (
            not isinstance(self.model, str)
            or not self.model.strip()
        ):
            raise ModelCatalogError("Invalid model name")

        if not isinstance(self.mode, ModelExecutionMode):
            raise ModelCatalogError("Invalid execution mode")

        if not isinstance(
            self.capabilities,
            (tuple, list, set, frozenset),
        ):
            raise ModelCatalogError("Invalid capabilities")

        if not self.capabilities or any(
            not isinstance(item, ModelCapability)
            for item in self.capabilities
        ):
            raise ModelCatalogError("Invalid capabilities")

        for value in (
            self.context_window,
            self.ram_mb,
            self.vram_mb,
        ):
            if value is not None and (
                type(value) is not int or value < 1
            ):
                raise ModelCatalogError(
                    "Invalid model resource requirement"
                )

        if type(self.enabled) is not bool:
            raise ModelCatalogError("Invalid enabled flag")

        object.__setattr__(
            self,
            "provider",
            self.provider.strip().lower(),
        )

        object.__setattr__(
            self,
            "model",
            self.model.strip(),
        )

        object.__setattr__(
            self,
            "capabilities",
            frozenset(self.capabilities),
        )

    @property
    def model_id(self):
        return f"{self.provider}/{self.model}"

    def supports(self, capability):
        return capability in self.capabilities


class ModelCatalog:
    def __init__(self):
        self._models: dict[str, ModelSpec] = {}

    def register(self, spec: ModelSpec):
        if not isinstance(spec, ModelSpec):
            raise ModelCatalogError("Expected ModelSpec")

        if spec.model_id in self._models:
            raise ModelCatalogError(
                f"Duplicate model: {spec.model_id}"
            )

        self._models[spec.model_id] = spec

        return spec

    def get(self, model_id: str) -> ModelSpec:
        try:
            return self._models[model_id]

        except KeyError:
            raise ModelCatalogError(
                f"Model not found: {model_id}"
            ) from None

    def list_models(
        self,
        *,
        provider=None,
        mode=None,
        capability=None,
        enabled_only=False,
    ) -> tuple[ModelSpec, ...]:
        return tuple(sorted(
            (
                spec
                for spec in self._models.values()
                if (
                    provider is None
                    or spec.provider == provider.lower()
                )
                and (
                    mode is None
                    or spec.mode == mode
                )
                and (
                    capability is None
                    or spec.supports(capability)
                )
                and (
                    not enabled_only
                    or spec.enabled
                )
            ),
            key=lambda spec: spec.model_id,
        ))

    def count(self):
        return len(self._models)
