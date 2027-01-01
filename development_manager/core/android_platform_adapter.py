from development_manager.core.platform_environment import (
    HostPlatform,
    detect_host,
)

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
)

from development_manager.core.platform_adapter import (
    PlatformAdapter,
    PlatformAdapterError,
)


class AndroidPlatformAdapter(PlatformAdapter):

    @property
    def platform(self):
        return HostPlatform.ANDROID

    def collect_capabilities(self, environment):

        if detect_host() != environment:
            raise PlatformAdapterError("Local environment mismatch")

        return DeviceCapabilities(
            environment=environment,
            logical_cpus=None,
            memory_bytes=None,
            accelerators=(),
            features=(),
        )
