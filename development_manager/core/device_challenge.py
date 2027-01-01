import re
import json
import time
import secrets

from dataclasses import dataclass
from threading import RLock

from development_manager.core.device_identity import (
    public_key_fingerprint,
    verify_device_signature,
)

from development_manager.core.device_trust import (
    DeviceTrustError,
)


@dataclass(frozen=True, slots=True)
class DeviceChallenge:
    challenge_id: str
    device_id: str
    key_fingerprint: str
    nonce: bytes
    created_at: float
    expires_at: float
    server_id: str
    purpose: str
    scope_digest: str | None

    def is_expired(self):
        return time.monotonic() >= self.expires_at

    def message(self):
        payload = {
            "version": 2,
            "server_id": self.server_id,
            "purpose": self.purpose,
            "scope_digest": self.scope_digest,
            "challenge_id": self.challenge_id,
            "device_id": self.device_id,
            "key_fingerprint": self.key_fingerprint,
            "nonce": self.nonce.hex(),
        }

        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")


class DeviceChallengeManager:

    TTL_SECONDS = 60
    MAX_PENDING = 128

    def __init__(self, *, server_id=None):
        if server_id is None:
            server_id = secrets.token_hex(32)

        if (
            type(server_id) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", server_id)
        ):
            raise ValueError("Invalid server identity")

        self._server_id = server_id
        self._pending = {}
        self._lock = RLock()

    @property
    def server_id(self):
        return self._server_id

    def _purge_expired(self):
        for key, record in tuple(self._pending.items()):
            challenge, _ = record

            if challenge.is_expired():
                del self._pending[key]

    def create(
        self,
        device_id,
        public_key,
        *,
        purpose="jarvis_device_authentication",
        scope_digest=None,
    ):
        if type(purpose) is not str or purpose not in (
            "jarvis_device_authentication",
            "jarvis_device_enrollment",
        ):
            raise DeviceTrustError("Invalid challenge purpose")

        if purpose == "jarvis_device_enrollment":
            if (
                type(scope_digest) is not str
                or not re.fullmatch(r"[a-f0-9]{64}", scope_digest)
            ):
                raise DeviceTrustError("Invalid enrollment scope")
        elif scope_digest is not None:
            raise DeviceTrustError("Unexpected enrollment scope")

        if (
            type(device_id) is not str
            or not re.fullmatch(
                r"[A-Za-z0-9_.:-]{1,128}", device_id
            )
        ):
            raise DeviceTrustError("Invalid device identity")

        fingerprint = public_key_fingerprint(public_key)

        with self._lock:
            self._purge_expired()

            if len(self._pending) >= self.MAX_PENDING:
                raise DeviceTrustError("Challenge limit exceeded")

            if any(
                challenge.device_id == device_id
                for challenge, _ in self._pending.values()
            ):
                raise DeviceTrustError("Challenge already exists")

            now = time.monotonic()

            challenge = DeviceChallenge(
                challenge_id=secrets.token_hex(16),
                device_id=device_id,
                key_fingerprint=fingerprint,
                nonce=secrets.token_bytes(32),
                created_at=now,
                expires_at=now + self.TTL_SECONDS,
                server_id=self._server_id,
                purpose=purpose,
                scope_digest=scope_digest,
            )

            if challenge.challenge_id in self._pending:
                raise DeviceTrustError("Challenge identity conflict")

            self._pending[challenge.challenge_id] = (
                challenge,
                public_key,
            )

            return challenge

    def invalidate_device(self, device_id):
        if type(device_id) is not str:
            return 0

        with self._lock:
            self._purge_expired()

            keys = [
                key
                for key, record in self._pending.items()
                if record[0].device_id == device_id
            ]

            for key in keys:
                del self._pending[key]

            return len(keys)

    def pending_count(self):
        with self._lock:
            self._purge_expired()
            return len(self._pending)

    def verify(self, challenge_id, device_id, signature):
        if (
            type(challenge_id) is not str
            or not re.fullmatch(r"[a-f0-9]{32}", challenge_id)
            or type(device_id) is not str
            or not re.fullmatch(
                r"[A-Za-z0-9_.:-]{1,128}", device_id
            )
        ):
            return False

        with self._lock:
            self._purge_expired()

            record = self._pending.get(challenge_id)

            if record is None:
                return False

            challenge, public_key = record

            if challenge.device_id != device_id:
                return False

            if not verify_device_signature(
                public_key,
                challenge.message(),
                signature,
            ):
                return False

            if challenge.is_expired():
                del self._pending[challenge_id]
                return False

            del self._pending[challenge_id]

            return True
