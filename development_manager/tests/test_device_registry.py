import pytest

from development_manager.core.platform_environment import (
    HostPlatform,
    HostArchitecture,
    HostEnvironment,
    classify_role,
)

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
    DeviceFeature,
    Accelerator,
    AcceleratorBackend,
    MemoryKind,
)

from development_manager.core.device_registry import (
    DeviceRegistry,
    DeviceRegistryError,
    DeviceRecord,
    DeviceState,
)


def make_device(device_id="node1", host=HostPlatform.LINUX, **kwargs):
    env = HostEnvironment(
        platform=host,
        architecture=HostArchitecture.X86_64,
        role=classify_role(host),
    )

    return DeviceRecord(
        device_id=device_id,
        name=device_id,
        capabilities=DeviceCapabilities(
            environment=env,
            **kwargs,
        ),
    )


def test_register_device():
    registry = DeviceRegistry()
    record = make_device()

    assert registry.register(record) == record
    assert registry.get("node1") == record
    assert len(registry) == 1


def test_duplicate_registration():
    registry = DeviceRegistry()
    record = make_device()

    registry.register(record)
    registry.register(record)

    assert len(registry) == 1


def test_identity_conflict():
    registry = DeviceRegistry()
    registry.register(make_device())

    with pytest.raises(DeviceRegistryError):
        registry.register(
            make_device(host=HostPlatform.WINDOWS)
        )


def test_unsupported_platform():
    registry = DeviceRegistry()

    with pytest.raises(DeviceRegistryError):
        registry.register(
            make_device(host=HostPlatform.UNKNOWN)
        )


def test_device_lifecycle():
    registry = DeviceRegistry()
    registry.register(make_device())

    for state in (
        DeviceState.ONLINE,
        DeviceState.OFFLINE,
        DeviceState.ONLINE,
        DeviceState.BLOCKED,
    ):
        result = registry.set_state("node1", state)
        assert result.state is state


@pytest.mark.parametrize("state", [
    DeviceState.ONLINE,
    DeviceState.OFFLINE,
    DeviceState.REGISTERED,
])
def test_blocked_device_cannot_return(state):
    registry = DeviceRegistry()
    registry.register(make_device())
    registry.set_state("node1", DeviceState.BLOCKED)

    with pytest.raises(DeviceRegistryError):
        registry.set_state("node1", state)


def test_unknown_device():
    registry = DeviceRegistry()

    with pytest.raises(DeviceRegistryError):
        registry.set_state("missing", DeviceState.ONLINE)


def test_online_compute_nodes():
    registry = DeviceRegistry()

    registry.register(make_device("station"))
    registry.register(make_device("laptop"))
    registry.register(
        make_device("phone", HostPlatform.ANDROID)
    )

    registry.set_state("station", DeviceState.ONLINE)
    registry.set_state("phone", DeviceState.ONLINE)

    assert len(registry.compute_nodes()) == 1
    assert registry.compute_nodes()[0].device_id == "station"

    assert len(registry.mobile_clients()) == 1
    assert registry.mobile_clients()[0].device_id == "phone"


GIB = 1024**3


def make_station():
    return make_device(
        "station",
        logical_cpus=16,
        memory_bytes=128 * GIB,
        accelerators=tuple(
            Accelerator(
                device_id=f"gpu{i}",
                name="RTX 2080 Ti",
                backend=AcceleratorBackend.CUDA,
                memory_bytes=22 * GIB,
                memory_kind=MemoryKind.DEDICATED,
            )
            for i in range(2)
        ),
        features=(DeviceFeature.PYTHON_EXECUTION,),
    )


@pytest.mark.parametrize("requirements, expected", [
    ({}, 1),
    ({"min_cpus": 16}, 1),
    ({"min_cpus": 32}, 0),
    ({"min_ram": 128 * GIB}, 1),
    ({"min_ram": 256 * GIB}, 0),
    ({"min_vram": 22 * GIB}, 1),
    ({"min_vram": 24 * GIB}, 0),
    ({"min_vram": 44 * GIB}, 0),
    ({"backend": AcceleratorBackend.CUDA}, 1),
    ({"backend": AcceleratorBackend.METAL}, 0),
    ({"feature": DeviceFeature.PYTHON_EXECUTION}, 1),
    ({"feature": DeviceFeature.MACOS_CONTROL}, 0),
])
def test_compute_resource_selection(requirements, expected):
    registry = DeviceRegistry()
    registry.register(make_station())
    registry.set_state("station", DeviceState.ONLINE)

    result = registry.select_compute_nodes(**requirements)

    assert len(result) == expected


@pytest.mark.parametrize("state", [
    DeviceState.REGISTERED,
    DeviceState.OFFLINE,
    DeviceState.BLOCKED,
])
def test_unavailable_station_excluded(state):
    registry = DeviceRegistry()
    registry.register(make_station())
    registry.set_state("station", state)

    assert registry.select_compute_nodes() == ()


@pytest.mark.parametrize("requirements", [
    {"min_cpus": -1},
    {"min_cpus": True},
    {"min_cpus": 4097},
    {"min_ram": -1},
    {"min_ram": "128"},
    {"min_vram": -1},
    {"min_vram": 1.5},
    {"min_vram": 1024**5 + 1},
])
def test_invalid_resource_requirements(requirements):
    registry = DeviceRegistry()

    with pytest.raises(ValueError):
        registry.select_compute_nodes(**requirements)


def test_concurrent_registration():
    from concurrent.futures import ThreadPoolExecutor

    registry = DeviceRegistry()
    record = make_device()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(
            registry.register,
            [record] * 100,
        ))

    assert len(registry) == 1
    assert all(result == record for result in results)


def test_concurrent_unique_devices():
    from concurrent.futures import ThreadPoolExecutor

    registry = DeviceRegistry()
    records = [
        make_device(f"node{i}")
        for i in range(100)
    ]

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(registry.register, records))

    assert len(registry) == 100
    assert len(registry.list_devices()) == 100


def test_device_limit():
    registry = DeviceRegistry()

    for i in range(registry.MAX_DEVICES):
        registry.register(make_device(f"node{i}"))

    with pytest.raises(DeviceRegistryError):
        registry.register(make_device("overflow"))

    assert len(registry) == registry.MAX_DEVICES


def test_concurrent_identity_conflict():
    from concurrent.futures import ThreadPoolExecutor

    registry = DeviceRegistry()

    records = [
        make_device("node1", HostPlatform.LINUX),
        make_device("node1", HostPlatform.WINDOWS),
    ]

    def register(record):
        try:
            registry.register(record)
            return True
        except DeviceRegistryError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(register, records))

    assert results.count(True) == 1
    assert results.count(False) == 1
    assert len(registry) == 1


def test_concurrent_device_blocking():
    from concurrent.futures import ThreadPoolExecutor

    registry = DeviceRegistry()
    registry.register(make_device())

    def change(state):
        try:
            registry.set_state("node1", state)
        except DeviceRegistryError:
            pass

    states = [
        DeviceState.ONLINE,
        DeviceState.OFFLINE,
        DeviceState.BLOCKED,
    ] * 30

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(change, states))

    assert registry.get("node1").state is DeviceState.BLOCKED
    assert registry.compute_nodes() == ()


def test_registration_cannot_reset_blocked_device():
    registry = DeviceRegistry()
    record = make_device()

    registry.register(record)
    registry.set_state("node1", DeviceState.BLOCKED)

    with pytest.raises(DeviceRegistryError):
        registry.register(record)

    assert registry.get("node1").state is DeviceState.BLOCKED
