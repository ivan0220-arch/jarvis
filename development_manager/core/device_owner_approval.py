import asyncio

from dataclasses import dataclass

from development_manager.core.device_approval_scope import (
    DeviceApprovalScope,
)

from development_manager.security.approval_system import (
    ApprovalSystem,
    ApprovalDecision,
)


@dataclass(frozen=True, slots=True)
class PendingDeviceApproval:
    request_id: str
    approval_id: str
    device_id: str
    scope_digest: str


class DeviceOwnerApproval:

    MAX_PENDING = 32

    def __init__(self, *, owner_authorizer=None):
        if (
            owner_authorizer is not None
            and not callable(owner_authorizer)
        ):
            raise TypeError("Invalid owner authorizer")

        self._authorizer = owner_authorizer
        self._pending = {}
        self._loop = None

    def _check_loop(self):
        loop = asyncio.get_running_loop()

        if self._loop is None:
            self._loop = loop

        if self._loop is not loop:
            raise RuntimeError("Invalid approval event loop")

    async def request_approval(self, scope):

        self._check_loop()

        if type(scope) is not DeviceApprovalScope:
            raise TypeError("Invalid approval scope")

        if self._authorizer is None:
            return False

        if len(self._pending) >= self.MAX_PENDING:
            return False

        if scope.request_id in self._pending:
            return False

        if any(
            saved.device_id == scope.device_id
            for saved, _ in self._pending.values()
        ):
            return False

        approvals = ApprovalSystem(
            default_timeout=120.0,
            auto_approve=False,
        )

        self._pending[scope.request_id] = (
            scope,
            approvals,
        )

        try:
            decision = await approvals.request(
                reason=f"Device approval SHA256: {scope.digest}",
                step_id=scope.request_id,
            )

            return decision is ApprovalDecision.GRANTED

        finally:
            self._pending.pop(scope.request_id, None)

    def list_pending(self):
        self._check_loop()

        return tuple(
            PendingDeviceApproval(
                request_id=scope.request_id,
                approval_id=request.request_id,
                device_id=scope.device_id,
                scope_digest=scope.digest,
            )
            for scope, approvals in self._pending.values()
            for request in approvals.list_pending()
        )

    def decide(
        self,
        request_id,
        approval_id,
        scope_digest,
        *,
        owner_context,
        grant,
    ):
        if (
            self._authorizer is None
            or type(grant) is not bool
            or type(request_id) is not str
            or type(approval_id) is not str
            or type(scope_digest) is not str
        ):
            return False

        try:
            self._check_loop()

            if self._authorizer(owner_context) is not True:
                return False

        except Exception:
            return False

        pending = self._pending.get(request_id)

        if pending is None:
            return False

        scope, approvals = pending

        if scope.digest != scope_digest:
            return False

        request = approvals.get(approval_id)

        if (
            request is None
            or request.decision is not ApprovalDecision.PENDING
        ):
            return False

        if grant:
            approvals.grant(approval_id)
            return request.decision is ApprovalDecision.GRANTED

        approvals.reject(approval_id)

        return request.decision is ApprovalDecision.REJECTED
