import os
import importlib.util


from development_manager.core.platform_environment import (
    HostPlatform,
    detect_host,
)

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
    DeviceFeature,
)

from development_manager.core.platform_adapter import (
    PlatformAdapter,
    PlatformAdapterError,
)


class LinuxPlatformAdapter(PlatformAdapter):

    @property
    def platform(self):
        return HostPlatform.LINUX

    def collect_capabilities(self, environment):

        if detect_host() != environment:
            raise PlatformAdapterError("Local environment mismatch")

        features = [DeviceFeature.PYTHON_EXECUTION]

        if importlib.util.find_spec("pytest") is not None:
            features.append(DeviceFeature.PYTEST_EXECUTION)

        return DeviceCapabilities(
            environment=environment,
            logical_cpus=os.cpu_count(),
            memory_bytes=os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"),
            features=tuple(features),
        )
