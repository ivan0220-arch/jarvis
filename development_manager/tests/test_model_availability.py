import pytest
from development_manager.intelligence.model_adapter import LocalEchoAdapter
from development_manager.intelligence.model_catalog import (
    ModelCatalog, ModelSpec, ModelCapability, ModelExecutionMode,
)
from development_manager.intelligence.model_registry import ModelRegistry
from development_manager.intelligence.model_availability import (
    ModelAvailabilityMonitor, ModelAvailabilityState as State,
)
@pytest.fixture
def env():
    catalog = ModelCatalog()
    spec = ModelSpec(
        provider="local",
        model="local-echo-v1",
        mode=ModelExecutionMode.LOCAL,
        capabilities=frozenset({ModelCapability.CHAT}),
    )
    catalog.register(spec)
    registry = ModelRegistry(catalog)
    now = [100.0]
    monitor = ModelAvailabilityMonitor(
        catalog, registry, ttl=60, clock=lambda: now[0]
    )
    return catalog, registry, monitor, spec.model_id, now
def test_unbound(env):
    _, _, monitor, mid, _ = env
    assert monitor.get_status(mid).state == State.UNBOUND
def test_unknown(env):
    _, registry, monitor, mid, _ = env
    registry.bind(mid, LocalEchoAdapter())
    assert monitor.get_status(mid).state == State.UNKNOWN
@pytest.mark.parametrize("available,state", [
    (True, State.READY),
    (False, State.UNAVAILABLE),
])
def test_check(env, available, state):
    _, registry, monitor, mid, _ = env
    binding = registry.bind(mid, LocalEchoAdapter())
    monitor.record_check(binding, available)
    assert monitor.get_status(mid).state == state
@pytest.mark.parametrize("age,expected", [
    (0, State.READY),
    (59, State.READY),
    (60, State.UNKNOWN),
    (-1, State.UNKNOWN),
])
def test_expiration(env, age, expected):
    _, registry, monitor, mid, now = env
    binding = registry.bind(mid, LocalEchoAdapter())
    monitor.record_check(binding, True)
    now[0] += age
    assert monitor.get_status(mid).state == expected
def test_recovery(env):
    _, registry, monitor, mid, _ = env
    binding = registry.bind(mid, LocalEchoAdapter())
    monitor.record_check(binding, False)
    monitor.record_check(binding, True)
    assert monitor.get_status(mid).available
def test_unbind(env):
    _, registry, monitor, mid, _ = env
    binding = registry.bind(mid, LocalEchoAdapter())
    monitor.record_check(binding, True)
    registry.unbind(mid)
    assert monitor.get_status(mid).state == State.UNBOUND
def test_rebind(env):
    _, registry, monitor, mid, _ = env
    adapter = LocalEchoAdapter()
    old = registry.bind(mid, adapter)
    monitor.record_check(old, True)
    registry.unbind(mid)
    registry.bind(mid, adapter)
    assert monitor.get_status(mid).state == State.UNKNOWN
    with pytest.raises(ValueError):
        monitor.record_check(old, True)
def test_disabled(env):
    catalog, _, monitor, _, _ = env
    spec = ModelSpec(
        provider="cloud",
        model="disabled-model",
        mode=ModelExecutionMode.CLOUD,
        capabilities=frozenset({ModelCapability.CODE}),
        enabled=False,
    )
    catalog.register(spec)
    assert monitor.get_status(spec.model_id).state == State.DISABLED
def test_ready_models(env):
    _, registry, monitor, mid, _ = env
    assert monitor.ready_models() == ()
    binding = registry.bind(mid, LocalEchoAdapter())
    monitor.record_check(binding, True)
    assert monitor.ready_models() == (mid,)
@pytest.mark.parametrize("ttl", [0, -1, True, float("inf"), float("nan"), "60"])
def test_invalid_ttl(env, ttl):
    catalog, registry, _, _, _ = env
    with pytest.raises(ValueError):
        ModelAvailabilityMonitor(catalog, registry, ttl=ttl)
def test_invalid_availability(env):
    _, registry, monitor, mid, _ = env
    binding = registry.bind(mid, LocalEchoAdapter())
    with pytest.raises(TypeError):
        monitor.record_check(binding, "yes")
