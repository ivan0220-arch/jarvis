import hashlib
import re
import secrets
import time

from dataclasses import dataclass

from development_manager.core.device_authentication import (
    DeviceAuthenticationManager,
)
from development_manager.core.trusted_device_registry import (
    TrustedDeviceRegistry,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustState,
    DeviceTrustError,
)


@dataclass(frozen=True, slots=True)
class DeviceSession:
    session_id: str
    device_id: str
    key_fingerprint: str
    created_at: float
    expires_at: float

    def is_expired(self):
        return time.monotonic() >= self.expires_at


class DeviceSessionManager:

    TTL_SECONDS = 1800
    MAX_SESSIONS = 1024

    def __init__(self, registry):
        if type(registry) is not TrustedDeviceRegistry:
            raise TypeError("Invalid trusted registry")

        self._registry = registry

        self._auth = DeviceAuthenticationManager(
            registry,
            server_id=registry.server_id,
        )

        self._sessions = {}

    def _purge_expired(self):
        for digest, session in tuple(self._sessions.items()):
            device = self._registry.get(session.device_id)

            if (
                session.is_expired()
                or device is None
                or device.state is not DeviceTrustState.TRUSTED
                or device.key_fingerprint != session.key_fingerprint
            ):
                del self._sessions[digest]

    @staticmethod
    def _token_digest(token):
        if type(token) is not str:
            return None

        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None

        return hashlib.sha256(
            token.encode("ascii")
        ).hexdigest()

    def begin(self, device_id):
        self._registry._check_loop()

        return self._auth.begin(device_id)

    def complete(self, challenge_id, device_id, signature):
        self._registry._check_loop()
        self._purge_expired()

        if not self._auth.authenticate(
            challenge_id,
            device_id,
            signature,
        ):
            raise DeviceTrustError("Authentication failed")

        device = self._registry.get(device_id)

        if (
            device is None
            or device.state is not DeviceTrustState.TRUSTED
        ):
            raise DeviceTrustError("Device access denied")

        existing = [
            digest
            for digest, session in self._sessions.items()
            if session.device_id == device_id
        ]

        if not existing and len(
            self._sessions
        ) >= self.MAX_SESSIONS:
            raise DeviceTrustError("Session limit exceeded")

        token = secrets.token_urlsafe(32)
        digest = self._token_digest(token)

        if digest in self._sessions:
            raise DeviceTrustError("Session token conflict")

        now = time.monotonic()

        session = DeviceSession(
            session_id=secrets.token_hex(16),
            device_id=device_id,
            key_fingerprint=device.key_fingerprint,
            created_at=now,
            expires_at=now + self.TTL_SECONDS,
        )

        for old_digest in existing:
            del self._sessions[old_digest]

        self._sessions[digest] = session

        return session, token

    def validate(self, token):
        self._registry._check_loop()
        self._purge_expired()

        digest = self._token_digest(token)

        if digest is None:
            return None

        session = self._sessions.get(digest)

        if session is None:
            return None

        device = self._registry.get(session.device_id)

        if (
            device is None
            or device.state is not DeviceTrustState.TRUSTED
            or device.key_fingerprint != session.key_fingerprint
        ):
            del self._sessions[digest]
            return None

        return session

    def allows(self, token, permission):
        self._registry._check_loop()

        if type(permission) is not DevicePermission:
            return False

        session = self.validate(token)

        if session is None:
            return False

        return self._registry.allows(
            session.device_id,
            permission,
        )

    def close(self, token):
        self._registry._check_loop()
        self._purge_expired()

        digest = self._token_digest(token)

        if digest is None:
            return False

        return self._sessions.pop(digest, None) is not None

    def active_count(self):
        self._registry._check_loop()
        self._purge_expired()

        return len(self._sessions)
