import pytest

from development_manager.core.platform_environment import (
    HostPlatform,
    HostArchitecture,
    HostEnvironment,
    DeviceRole,
)

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
    Accelerator,
    AcceleratorBackend,
    MemoryKind,
)

ENV = HostEnvironment(
    platform=HostPlatform.LINUX,
    architecture=HostArchitecture.X86_64,
    role=DeviceRole.COMPUTE_NODE,
)


@pytest.mark.parametrize("value", [
    0, -1, True, 1.5, "16", 4097,
])
def test_invalid_cpu_count(value):
    with pytest.raises(ValueError):
        DeviceCapabilities(
            environment=ENV,
            logical_cpus=value,
        )


@pytest.mark.parametrize("value", [
    0, -1, True, 1.5, "128", 1024**5 + 1,
])
def test_invalid_memory(value):
    with pytest.raises(ValueError):
        DeviceCapabilities(
            environment=ENV,
            memory_bytes=value,
        )


def test_dual_gpu_station():
    gpus = tuple(
        Accelerator(
            device_id=f"gpu{i}",
            name="RTX 2080 Ti",
            backend=AcceleratorBackend.CUDA,
            memory_bytes=22 * 1024**3,
            memory_kind=MemoryKind.DEDICATED,
        )
        for i in range(2)
    )

    caps = DeviceCapabilities(
        environment=ENV,
        memory_bytes=128 * 1024**3,
        accelerators=gpus,
    )

    assert len(caps.accelerators) == 2
    assert caps.memory_bytes == 128 * 1024**3
    assert all(
        gpu.memory_bytes == 22 * 1024**3
        for gpu in caps.accelerators
    )


def test_duplicate_gpu_rejected():
    gpu = Accelerator(
        device_id="gpu0",
        name="RTX 2080 Ti",
        backend=AcceleratorBackend.CUDA,
    )

    with pytest.raises(ValueError):
        DeviceCapabilities(
            environment=ENV,
            accelerators=(gpu, gpu),
        )
