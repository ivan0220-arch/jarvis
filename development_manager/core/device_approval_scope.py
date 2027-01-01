import re
import json
import hashlib

from dataclasses import dataclass

from development_manager.core.device_trust import (
    DevicePermission,
)


@dataclass(frozen=True, slots=True)
class DeviceApprovalScope:
    request_id: str
    device_id: str
    permissions: tuple[DevicePermission, ...]
    key_fingerprint: str | None = None

    def __post_init__(self):
        if self.key_fingerprint is not None:
            if (
                type(self.key_fingerprint) is not str
                or not re.fullmatch(
                    r"[a-f0-9]{64}", self.key_fingerprint
                )
            ):
                raise ValueError("Invalid key fingerprint")

        if (
            type(self.request_id) is not str
            or not re.fullmatch(r"[a-f0-9]{32}", self.request_id)
        ):
            raise ValueError("Invalid request identity")

        if (
            type(self.device_id) is not str
            or not re.fullmatch(
                r"[A-Za-z0-9_.:-]{1,128}", self.device_id
            )
        ):
            raise ValueError("Invalid device identity")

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

    @property
    def digest(self):
        payload = {
            "version": 2,
            "key_fingerprint": self.key_fingerprint,
            "purpose": "device_pairing",
            "request_id": self.request_id,
            "device_id": self.device_id,
            "permissions": sorted(
                p.value for p in self.permissions
            ),
        }

        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

        return hashlib.sha256(encoded).hexdigest()
