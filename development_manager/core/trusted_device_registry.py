import asyncio
from development_manager.core.device_trust_store import DeviceTrustStore
from dataclasses import replace

from development_manager.core.trusted_device import (
    TrustedDevice,
)
from development_manager.core.device_secure_enrollment import (
    SecureDeviceEnrollment,
)
from development_manager.core.device_trust import (
    DeviceTrustError,
    DevicePermission,
    DeviceTrustState,
)


class TrustedDeviceRegistry:

    MAX_DEVICES = 1024

    def __init__(
        self,
        *,
        owner_authorizer=None,
        server_id=None,
        store=None,
    ):
        if (
            owner_authorizer is not None
            and not callable(owner_authorizer)
        ):
            raise TypeError("Invalid owner authorizer")

        self._owner_authorizer = owner_authorizer
        if store is not None and type(store) is not DeviceTrustStore:
            raise TypeError("Invalid trust store")

        self._store = store

        if store is not None:
            if server_id is not None and server_id != store.server_id:
                raise DeviceTrustError("Server identity mismatch")
            server_id = store.server_id

        self._devices = {}
        self._refresh_devices()
        self._loop = None

        self._enrollment = SecureDeviceEnrollment(
            owner_authorizer=owner_authorizer,
            server_id=server_id,
        )

    @property
    def server_id(self):
        return self._enrollment.server_id

    def _refresh_devices(self):
        if self._store is not None:
            devices = self._store.load_devices()
            if len(devices) > self.MAX_DEVICES:
                raise DeviceTrustError("Device limit exceeded")
            self._devices = {d.device_id: d for d in devices}

    def _check_loop(self):
        loop = asyncio.get_running_loop()

        if self._loop is None:
            self._loop = loop

        if self._loop is not loop:
            raise RuntimeError("Invalid registry event loop")

        self._refresh_devices()

    def create_pairing(self, device_id):
        self._check_loop()

        if type(device_id) is not str:
            raise DeviceTrustError("Invalid device identity")

        if device_id in self._devices:
            raise DeviceTrustError("Device already registered")

        if len(self._devices) >= self.MAX_DEVICES:
            raise DeviceTrustError("Trusted device limit exceeded")

        return self._enrollment.create_pairing(device_id)

    def begin(
        self,
        request_id,
        device_id,
        token,
        public_key,
        permissions,
    ):
        self._check_loop()

        if type(device_id) is not str:
            raise DeviceTrustError("Invalid device identity")

        if device_id in self._devices:
            raise DeviceTrustError("Device already registered")

        return self._enrollment.begin(
            request_id,
            device_id,
            token,
            public_key,
            permissions,
        )

    async def complete(self, challenge_id, signature):
        self._check_loop()

        result = await self._enrollment.complete(
            challenge_id,
            signature,
        )

        if result is None:
            return None

        self._refresh_devices()

        scope, public_key = result

        device = TrustedDevice(
            device_id=scope.device_id,
            public_key=public_key,
            permissions=scope.permissions,
            approval_digest=scope.digest,
        )

        if device.key_fingerprint != scope.key_fingerprint:
            raise DeviceTrustError("Device key mismatch")

        if device.device_id in self._devices:
            raise DeviceTrustError("Device identity conflict")

        if len(self._devices) >= self.MAX_DEVICES:
            raise DeviceTrustError("Trusted device limit exceeded")

        if any(
            existing.public_key == device.public_key
            for existing in self._devices.values()
        ):
            raise DeviceTrustError("Device key already registered")

        if self._store is not None:
            self._store.save_device(device)

        self._devices[device.device_id] = device

        return device

    def get(self, device_id):
        self._check_loop()

        if type(device_id) is not str:
            return None

        return self._devices.get(device_id)

    def list_devices(self):
        self._check_loop()

        return tuple(
            self._devices[key]
            for key in sorted(self._devices)
        )

    def allows(self, device_id, permission):
        self._check_loop()

        if type(permission) is not DevicePermission:
            return False

        device = self.get(device_id)

        return (
            device is not None
            and device.allows(permission)
        )

    def list_pending(self):
        self._check_loop()
        return self._enrollment.list_pending()

    def decide(self, *args, **kwargs):
        self._check_loop()
        return self._enrollment.decide(*args, **kwargs)


    def revoke(self, device_id, *, owner_context):
        self._check_loop()

        if type(device_id) is not str:
            return False

        if self._owner_authorizer is None:
            return False

        try:
            if self._owner_authorizer(owner_context) is not True:
                return False
        except Exception:
            return False

        device = self._devices.get(device_id)

        if device is None:
            return False

        if device.state is DeviceTrustState.REVOKED:
            return True

        if self._store is not None:
            if not self._store.revoke_device(device_id):
                raise DeviceTrustError("Persistent revocation failed")

        self._devices[device_id] = replace(
            device,
            state=DeviceTrustState.REVOKED,
        )

        return True
