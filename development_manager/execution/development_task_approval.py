from __future__ import annotations

from threading import RLock

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)
from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)
from development_manager.execution.development_task_queue import (
    DevelopmentTaskQueue,
)
from development_manager.security.approval_system import (
    ApprovalSystem,
    ApprovalDecision,
)


class DevelopmentTaskApproval:
    def __init__(
        self,
        manager: DevelopmentTaskManager,
        timeout: float = 120.0,
    ) -> None:
        self._manager = manager

        self.approval_system = ApprovalSystem(
            default_timeout=timeout,
            auto_approve=False,
        )

        self._pending: set[str] = set()
        self._verified: set[str] = set()
        self._lock = RLock()

    def is_verified(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._verified

    async def request_approval(self, task_id: str):
        task = self._manager.get(task_id)

        if task.state != State.PLANNED:
            raise DevelopmentTaskError(
                "Only planned tasks can request approval"
            )

        with self._lock:
            if task_id in self._pending:
                raise DevelopmentTaskError(
                    "Approval request already pending"
                )

            self._pending.add(task_id)

        try:
            reason = (
                f"Development task: {task.title}\n"
                f"Description: {task.description}\n"
                f"Acceptance criteria: "
                f"{'; '.join(task.acceptance_criteria)}"
            )

            try:
                decision = await self.approval_system.request(
                    reason=reason,
                    step_id=task_id,
                )

            except TimeoutError:
                return self._manager.transition(
                    task_id,
                    State.CANCELLED,
                    expected_state=State.PLANNED,
                    reason="Approval timed out",
                )

            decision = getattr(decision, "decision", decision)

            if (
                decision is True
                or decision is ApprovalDecision.GRANTED
            ):
                updated = self._manager.transition(
                    task_id,
                    State.APPROVED,
                    expected_state=State.PLANNED,
                    reason="Owner approval granted",
                )

                with self._lock:
                    self._verified.add(task_id)

                return updated

            if (
                decision is False
                or decision is ApprovalDecision.REJECTED
            ):
                return self._manager.transition(
                    task_id,
                    State.CANCELLED,
                    expected_state=State.PLANNED,
                    reason="Approval not granted",
                )

            raise DevelopmentTaskError(
                "Unrecognized approval decision"
            )

        finally:
            with self._lock:
                self._pending.discard(task_id)

    def queue(self) -> DevelopmentTaskQueue:
        return DevelopmentTaskQueue(
            self._manager,
            approval_check=self.is_verified,
        )
