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
    COMPUTE_FEATURES,
)


def environment(host):
    return HostEnvironment(
        platform=host,
        architecture=HostArchitecture.ARM64,
        role=classify_role(host),
    )


@pytest.mark.parametrize("host", [
    HostPlatform.IOS,
    HostPlatform.ANDROID,
])
@pytest.mark.parametrize("feature", sorted(COMPUTE_FEATURES))
def test_mobile_compute_rejected(host, feature):
    with pytest.raises(ValueError):
        DeviceCapabilities(
            environment=environment(host),
            features=(feature,),
        )


@pytest.mark.parametrize("host", [
    HostPlatform.IOS,
    HostPlatform.ANDROID,
])
def test_mobile_client_allowed(host):
    caps = DeviceCapabilities(
        environment=environment(host),
        features=(
            DeviceFeature.CLIENT_API,
            DeviceFeature.VOICE_CLIENT,
            DeviceFeature.CAMERA_VIEW,
            DeviceFeature.NOTIFICATIONS,
            DeviceFeature.APPROVAL_UI,
        ),
    )
    assert caps.supports(DeviceFeature.CLIENT_API)
    assert not caps.supports(DeviceFeature.PYTHON_EXECUTION)
