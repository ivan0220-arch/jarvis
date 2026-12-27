from concurrent.futures import ThreadPoolExecutor

import pytest

from development_manager.intelligence.model_adapter import (
    ModelAdapter,
    ModelResponse,
    LocalEchoAdapter,
)

from development_manager.intelligence.model_catalog import (
    ModelCatalog,
    ModelSpec,
    ModelCatalogError,
    ModelCapability as Capability,
    ModelExecutionMode as Mode,
)

from development_manager.intelligence.model_registry import (
    ModelRegistry,
    ModelRegistryError,
)


class FakeAdapter(ModelAdapter):
    def __init__(self, model):
        self.model = model
        self.calls = 0

    async def complete(self, prompt, system=""):
        self.calls += 1

        return ModelResponse(
            text=prompt,
            model=self.model,
        )


@pytest.fixture
def catalog():
    catalog = ModelCatalog()

    catalog.register(
        ModelSpec(
            provider="openai",
            model="test-gpt-model",
            mode=Mode.CLOUD,
            capabilities={
                Capability.CODE,
                Capability.ANALYSIS,
            },
        )
    )

    return catalog


@pytest.fixture
def registry(catalog):
    return ModelRegistry(catalog)


def test_empty_registry(registry):
    assert registry.count() == 0
    assert registry.list_bindings() == ()


def test_bind_model(registry):
    adapter = FakeAdapter("test-gpt-model")

    binding = registry.bind(
        "openai/test-gpt-model",
        adapter,
    )

    assert binding.adapter is adapter
    assert registry.count() == 1

    assert registry.get(
        "openai/test-gpt-model"
    ) == binding


def test_binding_does_not_execute_model(registry):
    adapter = FakeAdapter("test-gpt-model")

    registry.bind(
        "openai/test-gpt-model",
        adapter,
    )

    assert adapter.calls == 0


def test_unknown_catalog_model(registry):
    with pytest.raises(ModelCatalogError):
        registry.bind(
            "unknown/model",
            FakeAdapter("model"),
        )


def test_invalid_adapter(registry):
    with pytest.raises(ModelRegistryError):
        registry.bind(
            "openai/test-gpt-model",
            object(),
        )


def test_model_mismatch_rejected(registry):
    with pytest.raises(ModelRegistryError):
        registry.bind(
            "openai/test-gpt-model",
            FakeAdapter("different-model"),
        )


def test_duplicate_binding(registry):
    registry.bind(
        "openai/test-gpt-model",
        FakeAdapter("test-gpt-model"),
    )

    with pytest.raises(ModelRegistryError):
        registry.bind(
            "openai/test-gpt-model",
            FakeAdapter("test-gpt-model"),
        )

    assert registry.count() == 1


def test_unbound_model(registry):
    with pytest.raises(ModelRegistryError):
        registry.get("openai/test-gpt-model")


def test_unbind_model(registry):
    adapter = FakeAdapter("test-gpt-model")

    registry.bind(
        "openai/test-gpt-model",
        adapter,
    )

    assert registry.is_bound(
        "openai/test-gpt-model"
    )

    removed = registry.unbind(
        "openai/test-gpt-model"
    )

    assert removed.adapter is adapter

    assert not registry.is_bound(
        "openai/test-gpt-model"
    )

    assert registry.count() == 0


def test_multiple_models(catalog, registry):
    catalog.register(
        ModelSpec(
            provider="deepseek",
            model="test-deepseek",
            mode=Mode.CLOUD,
            capabilities={Capability.CODE},
        )
    )

    registry.bind(
        "openai/test-gpt-model",
        FakeAdapter("test-gpt-model"),
    )

    registry.bind(
        "deepseek/test-deepseek",
        FakeAdapter("test-deepseek"),
    )

    assert [
        item.spec.model_id
        for item in registry.list_bindings()
    ] == [
        "deepseek/test-deepseek",
        "openai/test-gpt-model",
    ]


def test_disabled_model(catalog, registry):
    catalog.register(
        ModelSpec(
            provider="local",
            model="disabled",
            mode=Mode.LOCAL,
            capabilities={Capability.CODE},
            enabled=False,
        )
    )

    with pytest.raises(ModelRegistryError):
        registry.bind(
            "local/disabled",
            FakeAdapter("disabled"),
        )


def test_local_echo_binding(catalog, registry):
    catalog.register(
        ModelSpec(
            provider="local",
            model="local-echo-v1",
            mode=Mode.LOCAL,
            capabilities={Capability.CHAT},
        )
    )

    binding = registry.bind(
        "local/local-echo-v1",
        LocalEchoAdapter(),
    )

    assert isinstance(
        binding.adapter,
        LocalEchoAdapter,
    )


def test_concurrent_duplicate_binding(registry):
    def bind():
        try:
            registry.bind(
                "openai/test-gpt-model",
                FakeAdapter("test-gpt-model"),
            )

            return True

        except ModelRegistryError:
            return False

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _: bind(),
            range(20),
        ))

    assert results.count(True) == 1
    assert results.count(False) == 19
    assert registry.count() == 1
