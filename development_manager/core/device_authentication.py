from development_manager.core.device_challenge import (
    DeviceChallengeManager,
)
from development_manager.core.trusted_device_registry import (
    TrustedDeviceRegistry,
)
from development_manager.core.device_trust import (
    DeviceTrustState,
    DeviceTrustError,
)


class DeviceAuthenticationManager:

    def __init__(self, registry, *, server_id):
        if type(registry) is not TrustedDeviceRegistry:
            raise TypeError("Invalid trusted registry")

        if server_id is None:
            raise ValueError("Server identity required")

        if server_id != registry.server_id:
            raise ValueError("Server identity mismatch")

        self._registry = registry

        self._challenges = DeviceChallengeManager(
            server_id=server_id,
        )

        self._pending = {}

    def _purge_expired(self):
        for key, challenge in tuple(self._pending.items()):
            device = self._registry.get(
                challenge.device_id
            )

            if (
                device is None
                or device.state is not DeviceTrustState.TRUSTED
                or device.key_fingerprint != challenge.key_fingerprint
            ):
                self._challenges.invalidate_device(
                    challenge.device_id
                )
                del self._pending[key]

            elif challenge.is_expired():
                del self._pending[key]

    def begin(self, device_id):
        self._registry._check_loop()
        self._purge_expired()

        device = self._registry.get(device_id)

        if (
            device is None
            or device.state is not DeviceTrustState.TRUSTED
        ):
            raise DeviceTrustError("Device authentication denied")

        challenge = self._challenges.create(
            device.device_id,
            device.public_key,
            purpose="jarvis_device_authentication",
        )

        self._pending[challenge.challenge_id] = challenge

        return challenge

    def authenticate(self, challenge_id, device_id, signature):
        self._registry._check_loop()
        self._purge_expired()

        if type(challenge_id) is not str:
            return False

        challenge = self._pending.get(challenge_id)

        if challenge is None:
            return False

        device = self._registry.get(device_id)

        if (
            device is None
            or device.state is not DeviceTrustState.TRUSTED
            or challenge.device_id != device.device_id
            or challenge.key_fingerprint != device.key_fingerprint
        ):
            return False

        if not self._challenges.verify(
            challenge_id,
            device_id,
            signature,
        ):
            return False

        del self._pending[challenge_id]

        return True

    def pending_count(self):
        self._registry._check_loop()
        self._purge_expired()

        return len(self._pending)
