import pytest

from development_manager.core.platform_environment import (
    HostPlatform,
    HostArchitecture,
    HostEnvironment,
    DeviceRole,
)

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
    DeviceFeature,
)


@pytest.mark.parametrize("host", [
    HostPlatform.IOS,
    HostPlatform.ANDROID,
    HostPlatform.UNKNOWN,
])
def test_forged_compute_role(host):
    env = HostEnvironment(
        platform=host,
        architecture=HostArchitecture.ARM64,
        role=DeviceRole.COMPUTE_NODE,
    )

    with pytest.raises(ValueError):
        DeviceCapabilities(environment=env)


@pytest.mark.parametrize("host", [
    HostPlatform.WINDOWS,
    HostPlatform.LINUX,
    HostPlatform.MACOS,
])
def test_forged_mobile_role(host):
    env = HostEnvironment(
        platform=host,
        architecture=HostArchitecture.X86_64,
        role=DeviceRole.MOBILE_CLIENT,
    )

    with pytest.raises(ValueError):
        DeviceCapabilities(environment=env)


def test_unknown_platform_features_rejected():
    env = HostEnvironment(
        platform=HostPlatform.UNKNOWN,
        architecture=HostArchitecture.UNKNOWN,
        role=DeviceRole.UNSUPPORTED,
    )

    with pytest.raises(ValueError):
        DeviceCapabilities(
            environment=env,
            features=(DeviceFeature.CLIENT_API,),
        )
