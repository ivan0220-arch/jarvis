import re

from dataclasses import dataclass

from development_manager.core.device_identity import (
    public_key_fingerprint,
)

from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustState,
)


@dataclass(frozen=True, slots=True)
class TrustedDevice:
    device_id: str
    public_key: bytes
    permissions: tuple[DevicePermission, ...]
    approval_digest: str
    state: DeviceTrustState = DeviceTrustState.TRUSTED

    def __post_init__(self):
        if (
            type(self.device_id) is not str
            or not re.fullmatch(
                r"[A-Za-z0-9_.:-]{1,128}", self.device_id
            )
        ):
            raise ValueError("Invalid device identity")

        public_key_fingerprint(self.public_key)

        if (
            type(self.permissions) is not tuple
            or len(self.permissions) > len(DevicePermission)
            or any(
                type(p) is not DevicePermission
                for p in self.permissions
            )
            or len(set(self.permissions)) != len(self.permissions)
        ):
            raise ValueError("Invalid device permissions")

        if (
            type(self.approval_digest) is not str
            or not re.fullmatch(
                r"[a-f0-9]{64}", self.approval_digest
            )
        ):
            raise ValueError("Invalid approval digest")

        if type(self.state) is not DeviceTrustState:
            raise ValueError("Invalid trust state")

    @property
    def key_fingerprint(self):
        return public_key_fingerprint(self.public_key)

    def allows(self, permission):
        if type(permission) is not DevicePermission:
            return False

        return (
            self.state is DeviceTrustState.TRUSTED
            and permission in self.permissions
        )
