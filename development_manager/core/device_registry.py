from threading import RLock
from functools import wraps
import re

from dataclasses import dataclass
from enum import StrEnum

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
)


class DeviceState(StrEnum):
    REGISTERED = "registered"
    ONLINE = "online"
    OFFLINE = "offline"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class DeviceRecord:
    device_id: str
    name: str
    capabilities: DeviceCapabilities
    state: DeviceState = DeviceState.REGISTERED

    def __post_init__(self):
        if (
            type(self.device_id) is not str
            or not re.fullmatch(
                r"[A-Za-z0-9_.:-]{1,128}", self.device_id
            )
        ):
            raise ValueError("Invalid device identity")

        if (
            type(self.name) is not str
            or not 1 <= len(self.name) <= 128
            or not self.name.isprintable()
            or not self.name.strip()
        ):
            raise ValueError("Invalid device name")

        if type(self.capabilities) is not DeviceCapabilities:
            raise ValueError("Invalid capabilities")

        if type(self.state) is not DeviceState:
            raise ValueError("Invalid device state")


class DeviceRegistryError(ValueError):
    pass


def synchronized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class DeviceRegistry:
    MAX_DEVICES = 1024

    def __init__(self):
        self._devices = {}
        self._lock = RLock()

    @synchronized
    def register(self, record):
        if type(record) is not DeviceRecord:
            raise TypeError("Invalid device record")

        if record.state is not DeviceState.REGISTERED:
            raise DeviceRegistryError("Invalid initial state")

        if record.capabilities.environment.role.value == "unsupported":
            raise DeviceRegistryError("Unsupported device")

        existing = self._devices.get(record.device_id)

        if existing is not None:
            if existing != record:
                raise DeviceRegistryError("Device identity conflict")
            return existing

        if len(self._devices) >= self.MAX_DEVICES:
            raise DeviceRegistryError("Device limit exceeded")

        self._devices[record.device_id] = record
        return record

    @synchronized
    def get(self, device_id):
        if type(device_id) is not str:
            raise TypeError("Invalid device identity")

        return self._devices.get(device_id)

    @synchronized
    def list_devices(self):
        return tuple(
            self._devices[key]
            for key in sorted(self._devices)
        )

    @synchronized
    def __len__(self):
        return len(self._devices)

    @synchronized
    def set_state(self, device_id, state):
        from dataclasses import replace

        if type(state) is not DeviceState:
            raise TypeError("Invalid device state")

        record = self.get(device_id)

        if record is None:
            raise DeviceRegistryError("Unknown device")

        if record.state is state:
            return record

        allowed = {
            DeviceState.REGISTERED: {
                DeviceState.ONLINE,
                DeviceState.OFFLINE,
                DeviceState.BLOCKED,
            },
            DeviceState.ONLINE: {
                DeviceState.OFFLINE,
                DeviceState.BLOCKED,
            },
            DeviceState.OFFLINE: {
                DeviceState.ONLINE,
                DeviceState.BLOCKED,
            },
            DeviceState.BLOCKED: set(),
        }

        if state not in allowed[record.state]:
            raise DeviceRegistryError("Invalid state transition")

        updated = replace(record, state=state)
        self._devices[device_id] = updated
        return updated

    @synchronized
    def find(self, *, platform=None, role=None,
             state=None, feature=None):

        from development_manager.core.platform_environment import (
            HostPlatform, DeviceRole,
        )
        from development_manager.core.device_capabilities import (
            DeviceFeature,
        )

        for value, expected in (
            (platform, HostPlatform),
            (role, DeviceRole),
            (state, DeviceState),
            (feature, DeviceFeature),
        ):
            if value is not None and type(value) is not expected:
                raise TypeError("Invalid device filter")

        result = []

        for record in self.list_devices():
            caps = record.capabilities
            env = caps.environment

            if platform is not None and env.platform is not platform:
                continue

            if role is not None and env.role is not role:
                continue

            if state is not None and record.state is not state:
                continue

            if feature is not None and not caps.supports(feature):
                continue

            result.append(record)

        return tuple(result)

    @synchronized
    def compute_nodes(self):
        from development_manager.core.platform_environment import (
            DeviceRole,
        )

        return self.find(
            role=DeviceRole.COMPUTE_NODE,
            state=DeviceState.ONLINE,
        )

    @synchronized
    def mobile_clients(self):
        from development_manager.core.platform_environment import (
            DeviceRole,
        )

        return self.find(
            role=DeviceRole.MOBILE_CLIENT,
            state=DeviceState.ONLINE,
        )

    @synchronized
    def select_compute_nodes(
        self, *, min_cpus=0, min_ram=0,
        backend=None, min_vram=0, feature=None,
    ):
        from development_manager.core.device_capabilities import (
            AcceleratorBackend, MemoryKind, DeviceFeature,
        )

        for value, maximum in (
            (min_cpus, 4096),
            (min_ram, 1024**5),
            (min_vram, 1024**5),
        ):
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError("Invalid resource requirement")

        if backend is not None and type(backend) is not AcceleratorBackend:
            raise TypeError("Invalid accelerator backend")

        if feature is not None and type(feature) is not DeviceFeature:
            raise TypeError("Invalid required feature")

        result = []

        for record in self.compute_nodes():
            caps = record.capabilities

            if (caps.logical_cpus or 0) < min_cpus:
                continue

            if (caps.memory_bytes or 0) < min_ram:
                continue

            if feature is not None and not caps.supports(feature):
                continue

            if backend is not None or min_vram:
                if not any(
                    (backend is None or gpu.backend is backend)
                    and (
                        min_vram == 0
                        or (
                            gpu.memory_kind is MemoryKind.DEDICATED
                            and (gpu.memory_bytes or 0) >= min_vram
                        )
                    )
                    for gpu in caps.accelerators
                ):
                    continue

            result.append(record)

        return tuple(result)
