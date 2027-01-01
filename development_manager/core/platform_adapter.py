from abc import ABC, abstractmethod

from development_manager.core.platform_environment import (
    HostPlatform,
    HostEnvironment,
)

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
)


class PlatformAdapterError(RuntimeError):
    pass


class PlatformAdapter(ABC):

    @property
    @abstractmethod
    def platform(self) -> HostPlatform:
        raise NotImplementedError

    @abstractmethod
    def collect_capabilities(
        self,
        environment: HostEnvironment,
    ) -> DeviceCapabilities:
        raise NotImplementedError

    def inspect(
        self,
        environment: HostEnvironment,
    ) -> DeviceCapabilities:

        if type(environment) is not HostEnvironment:
            raise TypeError("Invalid host environment")

        if environment.platform is not self.platform:
            raise PlatformAdapterError("Platform mismatch")

        try:
            result = self.collect_capabilities(environment)
        except PlatformAdapterError:
            raise
        except Exception as error:
            raise PlatformAdapterError(
                "Capability collection failed"
            ) from error

        if type(result) is not DeviceCapabilities:
            raise PlatformAdapterError("Invalid capabilities")

        if result.environment != environment:
            raise PlatformAdapterError("Environment mismatch")

        return result
