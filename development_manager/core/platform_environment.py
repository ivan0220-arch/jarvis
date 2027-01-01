import platform
import sys

from dataclasses import dataclass
from enum import StrEnum


class HostPlatform(StrEnum):
    WINDOWS = "windows"
    LINUX = "linux"
    MACOS = "macos"
    IOS = "ios"
    ANDROID = "android"
    UNKNOWN = "unknown"


class HostArchitecture(StrEnum):
    X86_64 = "x86_64"
    X86 = "x86"
    ARM64 = "arm64"
    ARM32 = "arm32"
    UNKNOWN = "unknown"


class DeviceRole(StrEnum):
    COMPUTE_NODE = "compute_node"
    MOBILE_CLIENT = "mobile_client"
    UNSUPPORTED = "unsupported"


def classify_platform(platform_id, *, android_runtime=False):
    if type(platform_id) is not str or type(android_runtime) is not bool:
        raise TypeError("Invalid platform identity")

    value = platform_id.casefold()

    if android_runtime and value in ("linux", "android"):
        return HostPlatform.ANDROID

    return {
        "win32": HostPlatform.WINDOWS,
        "linux": HostPlatform.LINUX,
        "darwin": HostPlatform.MACOS,
        "ios": HostPlatform.IOS,
        "android": HostPlatform.ANDROID,
    }.get(value, HostPlatform.UNKNOWN)

def classify_architecture(machine):
    if type(machine) is not str:
        raise TypeError("Invalid architecture")

    value = machine.casefold()

    if value in ("amd64", "x86_64"):
        return HostArchitecture.X86_64

    if value in ("arm64", "aarch64"):
        return HostArchitecture.ARM64

    if value in ("x86", "i386", "i486", "i586", "i686"):
        return HostArchitecture.X86

    if value in ("arm", "armv7l", "armv8l"):
        return HostArchitecture.ARM32

    return HostArchitecture.UNKNOWN


def classify_role(host):
    if type(host) is not HostPlatform:
        raise TypeError("Invalid host platform")

    if host in (
        HostPlatform.WINDOWS,
        HostPlatform.LINUX,
        HostPlatform.MACOS,
    ):
        return DeviceRole.COMPUTE_NODE

    if host in (HostPlatform.IOS, HostPlatform.ANDROID):
        return DeviceRole.MOBILE_CLIENT

    return DeviceRole.UNSUPPORTED

@dataclass(frozen=True, slots=True)
class HostEnvironment:
    platform: HostPlatform
    architecture: HostArchitecture
    role: DeviceRole


def detect_host():
    host = classify_platform(
        sys.platform,
        android_runtime=callable(
            getattr(sys, "getandroidapilevel", None)
        ),
    )

    return HostEnvironment(
        platform=host,
        architecture=classify_architecture(platform.machine()),
        role=classify_role(host),
    )
