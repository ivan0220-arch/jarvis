import re

from development_manager.core.device_pairing_manager import (
    DevicePairingManager,
)
from development_manager.core.device_challenge import (
    DeviceChallengeManager,
)
from development_manager.core.device_identity import (
    public_key_fingerprint,
)
from development_manager.core.device_owner_approval import (
    DeviceOwnerApproval,
)
from development_manager.core.device_approval_scope import (
    DeviceApprovalScope,
)
from development_manager.core.device_trust import (
    DeviceTrustError,
)


class SecureDeviceEnrollment:

    def __init__(
        self,
        *,
        owner_authorizer=None,
        server_id=None,
    ):
        self._pairing = DevicePairingManager()
        self._challenges = DeviceChallengeManager(
            server_id=server_id,
        )
        self._approval = DeviceOwnerApproval(
            owner_authorizer=owner_authorizer,
        )

        self._pending = {}

    @property
    def server_id(self):
        return self._challenges.server_id

    def create_pairing(self, device_id):
        return self._pairing.create(device_id)

    def _purge_expired(self):
        for key, record in tuple(self._pending.items()):
            challenge, _, _ = record

            if challenge.is_expired():
                del self._pending[key]

    def begin(
        self,
        request_id,
        device_id,
        token,
        public_key,
        permissions,
    ):
        self._approval._check_loop()
        self._purge_expired()

        fingerprint = public_key_fingerprint(public_key)

        scope = DeviceApprovalScope(
            request_id=request_id,
            device_id=device_id,
            permissions=permissions,
            key_fingerprint=fingerprint,
        )

        self._pairing.consume(
            request_id,
            token,
            device_id=device_id,
        )

        challenge = self._challenges.create(
            device_id,
            public_key,
            purpose="jarvis_device_enrollment",
            scope_digest=scope.digest,
        )

        self._pending[challenge.challenge_id] = (
            challenge,
            scope,
            public_key,
        )

        return challenge

    async def complete(self, challenge_id, signature):
        self._approval._check_loop()
        self._purge_expired()

        if (
            type(challenge_id) is not str
            or not re.fullmatch(r"[a-f0-9]{32}", challenge_id)
        ):
            raise DeviceTrustError("Invalid challenge")

        record = self._pending.get(challenge_id)

        if record is None:
            raise DeviceTrustError("Invalid challenge")

        challenge, scope, public_key = record

        if not self._challenges.verify(
            challenge_id,
            scope.device_id,
            signature,
        ):
            raise DeviceTrustError("Invalid device signature")

        del self._pending[challenge_id]

        approved = await self._approval.request_approval(
            scope,
        )

        if not approved:
            return None

        return scope, public_key

    def list_pending(self):
        return self._approval.list_pending()

    def decide(self, *args, **kwargs):
        return self._approval.decide(*args, **kwargs)
