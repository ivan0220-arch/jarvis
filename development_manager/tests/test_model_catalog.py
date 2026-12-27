import pytest

from development_manager.intelligence.model_catalog import (
    ModelCatalog,
    ModelSpec,
    ModelCatalogError,
    ModelCapability as Capability,
    ModelExecutionMode as Mode,
)


def make_spec(**kwargs):
    data = {
        "provider": "openai",
        "model": "test-gpt-model",
        "mode": Mode.CLOUD,
        "capabilities": {
            Capability.CODE,
            Capability.ANALYSIS,
        },
    }

    data.update(kwargs)

    return ModelSpec(**data)


def test_model_creation():
    spec = make_spec()

    assert spec.model_id == "openai/test-gpt-model"
    assert spec.supports(Capability.CODE)
    assert not spec.supports(Capability.VISION)


def test_provider_normalization():
    spec = make_spec(
        provider=" OpenAI ",
        model=" test-model ",
    )

    assert spec.model_id == "openai/test-model"


def test_register_model():
    catalog = ModelCatalog()
    spec = make_spec()

    catalog.register(spec)

    assert catalog.count() == 1
    assert catalog.get(spec.model_id) == spec


def test_duplicate_registration():
    catalog = ModelCatalog()
    spec = make_spec()

    catalog.register(spec)

    with pytest.raises(ModelCatalogError):
        catalog.register(spec)


def test_unknown_model():
    with pytest.raises(ModelCatalogError):
        ModelCatalog().get("unknown")


def test_provider_filter():
    catalog = ModelCatalog()

    catalog.register(make_spec())

    catalog.register(make_spec(
        provider="deepseek",
        model="test-deepseek",
    ))

    assert len(
        catalog.list_models(provider="openai")
    ) == 1


def test_execution_mode_filter():
    catalog = ModelCatalog()

    catalog.register(make_spec())

    local = make_spec(
        provider="local",
        model="coder",
        mode=Mode.LOCAL,
        ram_mb=4096,
        vram_mb=8192,
    )

    catalog.register(local)

    assert catalog.list_models(mode=Mode.LOCAL) == (
        local,
    )


def test_capability_filter():
    catalog = ModelCatalog()

    spec = catalog.register(make_spec())

    catalog.register(make_spec(
        model="vision",
        capabilities={Capability.VISION},
    ))

    assert catalog.list_models(
        capability=Capability.CODE
    ) == (spec,)


def test_disabled_models():
    catalog = ModelCatalog()

    enabled = catalog.register(make_spec())

    catalog.register(make_spec(
        model="disabled-model",
        enabled=False,
    ))

    assert catalog.count() == 2

    assert catalog.list_models(
        enabled_only=True
    ) == (enabled,)


def test_same_model_name_different_providers():
    catalog = ModelCatalog()

    catalog.register(make_spec(
        model="coder",
        provider="first",
    ))

    catalog.register(make_spec(
        model="coder",
        provider="second",
    ))

    assert catalog.count() == 2


def test_capabilities_immutable():
    capabilities = {Capability.CODE}

    spec = make_spec(capabilities=capabilities)

    capabilities.add(Capability.VISION)

    assert spec.capabilities == frozenset({
        Capability.CODE
    })


@pytest.mark.parametrize(
    "kwargs",
    [
        {"provider": ""},
        {"model": ""},
        {"mode": "invalid"},
        {"capabilities": set()},
        {"capabilities": {"invalid"}},
        {"context_window": 0},
        {"ram_mb": -1},
        {"vram_mb": True},
        {"enabled": "true"},
    ],
)
def test_invalid_model_spec(kwargs):
    with pytest.raises(ModelCatalogError):
        make_spec(**kwargs)


def test_remote_model():
    spec = make_spec(
        provider="remote",
        model="station-coder",
        mode=Mode.REMOTE,
        vram_mb=22000,
    )

    assert spec.mode == Mode.REMOTE
    assert spec.vram_mb == 22000
