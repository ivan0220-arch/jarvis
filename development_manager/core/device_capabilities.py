import re

from dataclasses import dataclass
from enum import StrEnum

from development_manager.core.platform_environment import (
    HostEnvironment,
    HostPlatform,
    HostArchitecture,
    DeviceRole,
    classify_role,
)


class AcceleratorBackend(StrEnum):
    CUDA = "cuda"
    METAL = "metal"
    VULKAN = "vulkan"
    COREML = "coreml"
    NNAPI = "nnapi"


class MemoryKind(StrEnum):
    DEDICATED = "dedicated"
    SHARED = "shared"
    UNKNOWN = "unknown"


class DeviceFeature(StrEnum):
    PYTHON_EXECUTION = "python_execution"
    PYTEST_EXECUTION = "pytest_execution"
    WINDOWS_CONTROL = "windows_control"
    LINUX_SANDBOX = "linux_sandbox"
    MACOS_CONTROL = "macos_control"
    CLIENT_API = "client_api"
    VOICE_CLIENT = "voice_client"
    CAMERA_VIEW = "camera_view"
    NOTIFICATIONS = "notifications"
    APPROVAL_UI = "approval_ui"


@dataclass(frozen=True, slots=True)
class Accelerator:
    device_id: str
    name: str
    backend: AcceleratorBackend
    memory_bytes: int | None = None
    memory_kind: MemoryKind = MemoryKind.UNKNOWN

    def __post_init__(self):
        if (
            type(self.device_id) is not str
            or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", self.device_id)
            or type(self.name) is not str
            or not 1 <= len(self.name) <= 128
            or not self.name.isprintable()
            or type(self.backend) is not AcceleratorBackend
            or type(self.memory_kind) is not MemoryKind
        ):
            raise ValueError("Invalid accelerator")

        if self.memory_bytes is not None and (
            type(self.memory_bytes) is not int
            or not 1 <= self.memory_bytes <= 1024**5
        ):
            raise ValueError("Invalid accelerator memory")


COMPUTE_FEATURES = frozenset({
    DeviceFeature.PYTHON_EXECUTION,
    DeviceFeature.PYTEST_EXECUTION,
    DeviceFeature.WINDOWS_CONTROL,
    DeviceFeature.LINUX_SANDBOX,
    DeviceFeature.MACOS_CONTROL,
})


@dataclass(frozen=True, slots=True)
class DeviceCapabilities:
    environment: HostEnvironment
    logical_cpus: int | None = None
    memory_bytes: int | None = None
    accelerators: tuple[Accelerator, ...] = ()
    features: tuple[DeviceFeature, ...] = ()

    def __post_init__(self):
        env = self.environment

        if (
            type(env) is not HostEnvironment
            or type(env.platform) is not HostPlatform
            or type(env.architecture) is not HostArchitecture
            or env.role is not classify_role(env.platform)
        ):
            raise ValueError("Invalid device environment")

        for value, maximum in (
            (self.logical_cpus, 4096),
            (self.memory_bytes, 1024**5),
        ):
            if value is not None and (
                type(value) is not int
                or not 1 <= value <= maximum
            ):
                raise ValueError("Invalid device resources")

        if (
            type(self.accelerators) is not tuple
            or len(self.accelerators) > 64
            or any(type(a) is not Accelerator for a in self.accelerators)
        ):
            raise ValueError("Invalid accelerators")

        if (
            type(self.features) is not tuple
            or any(type(f) is not DeviceFeature for f in self.features)
            or len(set(self.features)) != len(self.features)
        ):
            raise ValueError("Invalid device features")

        if env.role is not DeviceRole.COMPUTE_NODE:
            if COMPUTE_FEATURES.intersection(self.features):
                raise ValueError("Compute features not permitted")

        allowed = {
            DeviceFeature.WINDOWS_CONTROL: {HostPlatform.WINDOWS},
            DeviceFeature.MACOS_CONTROL: {HostPlatform.MACOS},
            DeviceFeature.LINUX_SANDBOX: {
                HostPlatform.WINDOWS, HostPlatform.LINUX,
            },
        }

        for feature in self.features:
            if feature in allowed and env.platform not in allowed[feature]:
                raise ValueError("Incompatible device feature")

        backends = {
            AcceleratorBackend.CUDA: {HostPlatform.WINDOWS, HostPlatform.LINUX},
            AcceleratorBackend.METAL: {HostPlatform.MACOS, HostPlatform.IOS},
            AcceleratorBackend.COREML: {HostPlatform.MACOS, HostPlatform.IOS},
            AcceleratorBackend.VULKAN: {HostPlatform.WINDOWS, HostPlatform.LINUX, HostPlatform.ANDROID},
            AcceleratorBackend.NNAPI: {HostPlatform.ANDROID},
        }

        for accelerator in self.accelerators:
            if env.platform not in backends[accelerator.backend]:
                raise ValueError("Incompatible accelerator backend")

        identities = {
            (a.backend, a.device_id) for a in self.accelerators
        }

        if len(identities) != len(self.accelerators):
            raise ValueError("Duplicate accelerator")

        if env.role is DeviceRole.UNSUPPORTED and self.features:
            raise ValueError("Unsupported device")

    def supports(self, feature):
        if type(feature) is not DeviceFeature:
            raise TypeError("Invalid feature")

        return feature in self.features
