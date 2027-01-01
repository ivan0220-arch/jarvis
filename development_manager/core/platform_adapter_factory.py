from development_manager.core.platform_environment import (
    HostPlatform,
    detect_host,
)

from development_manager.core.platform_adapter import (
    PlatformAdapterError,
)


def create_platform_adapter(platform):

    if type(platform) is not HostPlatform:
        raise TypeError("Invalid host platform")

    if platform is HostPlatform.WINDOWS:
        from development_manager.core.windows_platform_adapter import (
            WindowsPlatformAdapter,
        )
        return WindowsPlatformAdapter()

    if platform is HostPlatform.LINUX:
        from development_manager.core.linux_platform_adapter import (
            LinuxPlatformAdapter,
        )
        return LinuxPlatformAdapter()

    if platform is HostPlatform.MACOS:
        from development_manager.core.macos_platform_adapter import (
            MacOSPlatformAdapter,
        )
        return MacOSPlatformAdapter()

    if platform is HostPlatform.IOS:
        from development_manager.core.ios_platform_adapter import (
            IOSPlatformAdapter,
        )
        return IOSPlatformAdapter()

    if platform is HostPlatform.ANDROID:
        from development_manager.core.android_platform_adapter import (
            AndroidPlatformAdapter,
        )
        return AndroidPlatformAdapter()

    raise PlatformAdapterError("Unsupported host platform")


def collect_local_capabilities():
    environment = detect_host()
    adapter = create_platform_adapter(environment.platform)
    return adapter.inspect(environment)
