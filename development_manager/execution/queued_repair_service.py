import asyncio

from development_manager.execution.code_generation import CodeGenerationRequest
from development_manager.execution.autonomous_repair import (
    AutonomousRepairService,
    RepairResult,
    RepairState,
)
from development_manager.execution.automatic_testing import AutomaticTestingService
from development_manager.execution.queued_pytest_backend import QueuedPytestBackend
from development_manager.execution.change_review import ChangeReviewService
from development_manager.execution.change_owner_approval import ChangeOwnerApproval
from development_manager.execution.controlled_apply import ControlledApplyService
from development_manager.execution.change_rollback import ControlledRollbackService


class QueuedRepairService:
    def __init__(
        self, runtime, suite, generator, workspace,
        *, owner_authorizer, max_attempts=3,
        test_timeout=600, approval_timeout=120, learning_guard=None,
    ):
        if not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        if learning_guard is not None:
            from development_manager.knowledge.repair_learning_guard import (
                RepairLearningGuard,
            )
            if (
                type(learning_guard) is not RepairLearningGuard
                or learning_guard.suite is not suite
            ):
                raise ValueError("Learning guard suite mismatch")

        self._runtime = runtime
        self._suite = suite
        self._workspace = workspace
        self._authorizer = owner_authorizer
        self._lock = asyncio.Lock()

        backend = QueuedPytestBackend(runtime, suite)

        reviewer = ChangeReviewService(
            AutomaticTestingService(
                backend, timeout_seconds=test_timeout
            )
        )

        self._repair = AutonomousRepairService(
            generator,
            reviewer,
            max_attempts=max_attempts,
            **({"learning_guard": learning_guard}
               if learning_guard is not None else {}),
        )

        self.approval = ChangeOwnerApproval(
            reviewer,
            owner_authorizer=self._authorized,
            timeout=approval_timeout,
        )

        self.apply = ControlledApplyService(
            self.approval, workspace
        )

        self.rollback = ControlledRollbackService(
            workspace, owner_authorizer=self._authorized
        )

    def _authorized(self, context):
        try:
            return self._authorizer(context) is True
        except Exception:
            return False

    async def prepare(self, request, *, owner_context, selection=None, learning_error_id=None):
        blocked = RepairResult(RepairState.BLOCKED)

        if (
            not self._authorized(owner_context)
            or type(request) is not CodeGenerationRequest
        ):
            return blocked

        async with self._lock:
            try:
                if not self._authorized(owner_context):
                    return blocked

                if not self._runtime.snapshot().active:
                    return blocked

                originals = {
                    target.path: (
                        target.base_content.encode("utf-8")
                        if target.base_content is not None
                        else None
                    )
                    for target in request.targets
                }

                snapshot = self._workspace.snapshot(tuple(originals))

                if snapshot.baseline_revision != self._suite.revision:
                    return blocked

                actual = {
                    item.path: item.content
                    for item in snapshot.files
                }

                if actual != originals:
                    return blocked

                result = await self._repair.run(
                    request,
                    baseline_revision=self._suite.revision,
                    selection=selection,
                    **({"learning_error_id": learning_error_id}
                       if learning_error_id is not None else {}),
                )

                if not self._authorized(owner_context):
                    return blocked

                return result

            except asyncio.CancelledError:
                raise
            except Exception:
                return RepairResult(RepairState.ERROR)
