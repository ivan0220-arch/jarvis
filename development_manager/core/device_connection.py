from development_manager.core.trusted_device_registry import (
    TrustedDeviceRegistry,
)
from development_manager.core.device_session import (
    DeviceSessionManager,
)
from development_manager.core.device_trust import (
    DevicePermission,
)


class DeviceConnectionManager:

    def __init__(
        self,
        *,
        owner_authorizer=None,
        server_id=None,
        store=None,
    ):
        self._registry = TrustedDeviceRegistry(
            owner_authorizer=owner_authorizer,
            server_id=server_id,
            store=store,
        )

        self._sessions = DeviceSessionManager(
            self._registry
        )

    @property
    def server_id(self):
        return self._registry.server_id

    def create_pairing(self, device_id):
        return self._registry.create_pairing(device_id)

    def begin_enrollment(
        self,
        request_id,
        device_id,
        token,
        public_key,
        permissions,
    ):
        return self._registry.begin(
            request_id,
            device_id,
            token,
            public_key,
            permissions,
        )

    async def complete_enrollment(
        self,
        challenge_id,
        signature,
    ):
        return await self._registry.complete(
            challenge_id,
            signature,
        )

    def list_pending_approvals(self):
        return self._registry.list_pending()

    def decide_enrollment(
        self,
        request_id,
        approval_id,
        scope_digest,
        *,
        owner_context,
        grant,
    ):
        return self._registry.decide(
            request_id,
            approval_id,
            scope_digest,
            owner_context=owner_context,
            grant=grant,
        )

    def begin_connection(self, device_id):
        return self._sessions.begin(device_id)

    def complete_connection(
        self,
        challenge_id,
        device_id,
        signature,
    ):
        return self._sessions.complete(
            challenge_id,
            device_id,
            signature,
        )

    def validate_connection(self, token):
        return self._sessions.validate(token)

    def allows(self, token, permission):
        if type(permission) is not DevicePermission:
            return False

        return self._sessions.allows(
            token, permission
        )

    def disconnect(self, token):
        return self._sessions.close(token)

    def revoke_device(self, device_id, *, owner_context):
        result = self._registry.revoke(
            device_id,
            owner_context=owner_context,
        )

        if result:
            self._sessions.active_count()
            self._sessions._auth.pending_count()

        return result

    def active_count(self):
        return self._sessions.active_count()

    def list_devices(self):
        return self._registry.list_devices()
