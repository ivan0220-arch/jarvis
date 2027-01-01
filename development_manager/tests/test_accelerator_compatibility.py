import pytest

from development_manager.core.platform_environment import (
    HostPlatform,
    HostArchitecture,
    HostEnvironment,
    classify_role,
)

from development_manager.core.device_capabilities import (
    Accelerator,
    AcceleratorBackend,
    DeviceCapabilities,
)

ALLOWED = {
    "windows": {"cuda", "vulkan"},
    "linux": {"cuda", "vulkan"},
    "macos": {"metal", "coreml"},
    "ios": {"metal", "coreml"},
    "android": {"vulkan", "nnapi"},
    "unknown": set(),
}


@pytest.mark.parametrize("host", list(HostPlatform))
@pytest.mark.parametrize("backend", list(AcceleratorBackend))
def test_backend_compatibility(host, backend):
    env = HostEnvironment(
        platform=host,
        architecture=HostArchitecture.ARM64,
        role=classify_role(host),
    )

    accelerator = Accelerator(
        device_id="gpu0",
        name="Test accelerator",
        backend=backend,
    )

    if backend.value in ALLOWED[host.value]:
        caps = DeviceCapabilities(
            environment=env,
            accelerators=(accelerator,),
        )
        assert caps.accelerators == (accelerator,)
    else:
        with pytest.raises(ValueError):
            DeviceCapabilities(
                environment=env,
                accelerators=(accelerator,),
            )
