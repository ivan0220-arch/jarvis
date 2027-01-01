from development_manager.core.device_pairing_manager import (
    DevicePairingManager,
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


class DeviceEnrollment:

    def __init__(self, *, owner_authorizer=None):
        self._pairing = DevicePairingManager()
        self._approval = DeviceOwnerApproval(
            owner_authorizer=owner_authorizer,
        )

    def create_pairing(self, device_id):
        return self._pairing.create(device_id)

    async def request_approval(
        self,
        request_id,
        device_id,
        token,
        permissions,
    ):
        scope = DeviceApprovalScope(
            request_id=request_id,
            device_id=device_id,
            permissions=permissions,
        )

        verified_device = self._pairing.consume(
            request_id,
            token,
            device_id=scope.device_id,
        )

        if verified_device != scope.device_id:
            raise DeviceTrustError("Invalid pairing identity")

        approved = await self._approval.request_approval(
            scope,
        )

        return scope if approved else None

    def list_pending(self):
        return self._approval.list_pending()

    def decide(
        self,
        request_id,
        approval_id,
        scope_digest,
        *,
        owner_context,
        grant,
    ):
        return self._approval.decide(
            request_id,
            approval_id,
            scope_digest,
            owner_context=owner_context,
            grant=grant,
        )
