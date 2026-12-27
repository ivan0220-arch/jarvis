import pytest

from development_manager.intelligence.model_adapter import ModelAdapter
from development_manager.intelligence.model_catalog import (
    ModelCatalog, ModelSpec,
    ModelCapability as Capability,
    ModelExecutionMode as Mode,
)
from development_manager.intelligence.model_registry import ModelRegistry
from development_manager.intelligence.model_availability import ModelAvailabilityMonitor
from development_manager.intelligence.resource_detection import (
    GPUResource, ResourceSnapshot,
)
from development_manager.intelligence.model_selection import (
    ModelSelector, ModelSelectionRequest,
)


class MockAdapter(ModelAdapter):
    def __init__(self, model):
        self.model = model

    async def complete(self, prompt, system=""):
        pytest.fail("Model execution is not allowed in selection")


@pytest.fixture
def env():
    catalog = ModelCatalog()
    registry = ModelRegistry(catalog)
    monitor = ModelAvailabilityMonitor(catalog, registry)

    def add(
        model, mode=Mode.LOCAL, ram=1024, vram=4096,
        context=32768, ready=True, enabled=True,
    ):
        spec = ModelSpec(
            provider="test",
            model=model,
            mode=mode,
            capabilities=frozenset({Capability.CODE}),
            ram_mb=ram,
            vram_mb=vram,
            context_window=context,
            enabled=enabled,
        )
        catalog.register(spec)

        if enabled:
            binding = registry.bind(spec.model_id, MockAdapter(model))
            if ready:
                monitor.record_check(binding, True)

        return spec

    return catalog, monitor, add


def resources(*gpus, ram=8192):
    return ResourceSnapshot(4, 16384, ram, tuple(gpus))


def test_select_gpu_model(env):
    catalog, monitor, add = env
    spec = add("local-code")
    selector = ModelSelector(catalog, monitor)

    result = selector.select(
        ModelSelectionRequest(Capability.CODE),
        resources(GPUResource(0, "GPU", 8192, 7000)),
    )

    assert result.model_id == spec.model_id
    assert result.gpu_index == 0


def test_best_gpu(env):
    catalog, monitor, add = env
    add("local-code")
    selector = ModelSelector(catalog, monitor)

    result = selector.select(
        ModelSelectionRequest(Capability.CODE),
        resources(
            GPUResource(0, "GPU-0", 22528, 18000),
            GPUResource(1, "GPU-1", 22528, 21000),
        ),
    )
    assert result.gpu_index == 1


def test_vram_not_combined(env):
    catalog, monitor, add = env
    add("large-model", vram=30000)
    selector = ModelSelector(catalog, monitor)

    result = selector.select(
        ModelSelectionRequest(Capability.CODE),
        resources(
            GPUResource(0, "GPU-0", 22528, 22000),
            GPUResource(1, "GPU-1", 22528, 22000),
        ),
    )
    assert result is None


def test_insufficient_ram(env):
    catalog, monitor, add = env
    add("local-code", ram=16000)
    selector = ModelSelector(catalog, monitor)

    assert selector.select(
        ModelSelectionRequest(Capability.CODE),
        resources(GPUResource(0, "GPU", 8192, 7000)),
    ) is None


def test_cpu_requires_explicit_configuration(env):
    catalog, monitor, add = env
    spec = add("cpu-model", vram=None)
    request = ModelSelectionRequest(Capability.CODE)

    assert ModelSelector(catalog, monitor).select(
        request, resources()
    ) is None

    selector = ModelSelector(
        catalog, monitor,
        cpu_only_models=frozenset({spec.model_id}),
    )

    assert selector.select(request, resources()).model_id == spec.model_id


def test_vram_reserve(env):
    catalog, monitor, add = env
    add("local-code", vram=4096)

    assert ModelSelector(catalog, monitor).select(
        ModelSelectionRequest(Capability.CODE),
        resources(GPUResource(0, "GPU", 8192, 4096)),
    ) is None


def test_cloud_disabled_by_default(env):
    catalog, monitor, add = env
    add("cloud-code", mode=Mode.CLOUD)

    assert ModelSelector(catalog, monitor).select(
        ModelSelectionRequest(Capability.CODE),
        resources(),
    ) is None


@pytest.mark.parametrize("mode", [Mode.CLOUD, Mode.REMOTE])
def test_external_model_allowed(env, mode):
    catalog, monitor, add = env
    spec = add("external-code", mode=mode)

    result = ModelSelector(catalog, monitor).select(
        ModelSelectionRequest(
            Capability.CODE, allowed_modes=(mode,),
        ),
        resources(),
    )
    assert result.model_id == spec.model_id


def test_local_priority(env):
    catalog, monitor, add = env
    local = add("local-code")
    add("cloud-code", mode=Mode.CLOUD)

    result = ModelSelector(catalog, monitor).select(
        ModelSelectionRequest(
            Capability.CODE,
            allowed_modes=(Mode.LOCAL, Mode.CLOUD),
        ),
        resources(GPUResource(0, "GPU", 8192, 7000)),
    )
    assert result.model_id == local.model_id


@pytest.mark.parametrize("options", [
    {"ready": False},
    {"enabled": False},
    {"context": 1024},
    {"context": None},
])
def test_unsuitable_models(env, options):
    catalog, monitor, add = env
    add("unsuitable", mode=Mode.CLOUD, **options)

    assert ModelSelector(catalog, monitor).select(
        ModelSelectionRequest(
            Capability.CODE,
            context_tokens=4096,
            allowed_modes=(Mode.CLOUD,),
        ),
        resources(),
    ) is None


@pytest.mark.parametrize("tokens", [0, -1, True, 1.5, "100"])
def test_invalid_context(tokens):
    with pytest.raises(ValueError):
        ModelSelectionRequest(
            Capability.CODE, context_tokens=tokens,
        )
