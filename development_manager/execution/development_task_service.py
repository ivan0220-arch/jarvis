from __future__ import annotations

from pathlib import Path

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskPriority as Priority,
)

from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)

from development_manager.execution.development_task_storage import (
    DevelopmentTaskStorage,
)

from development_manager.execution.development_task_approval import (
    DevelopmentTaskApproval,
)

from development_manager.execution.development_task_recovery import (
    DevelopmentTaskRecovery,
)


class DevelopmentTaskService:
    def __init__(
        self,
        database_path: str | Path,
        *,
        approval_timeout: float = 120.0,
        recover_interrupted: bool = False,
    ) -> None:
        self._storage = DevelopmentTaskStorage(database_path)

        self._manager = DevelopmentTaskManager(
            storage=self._storage
        )

        self.recovery_result = None

        if recover_interrupted:
            self.recovery_result = DevelopmentTaskRecovery(
                self._manager
            ).recover()

        self._approval = DevelopmentTaskApproval(
            self._manager,
            timeout=approval_timeout,
        )

        self._queue = self._approval.queue()

    @property
    def approval_system(self):
        return self._approval.approval_system

    def create_task(
        self,
        title,
        description,
        acceptance_criteria,
        *,
        priority=Priority.NORMAL,
        depends_on=(),
    ):
        return self._manager.create(
            title=title,
            description=description,
            acceptance_criteria=acceptance_criteria,
            priority=priority,
            depends_on=depends_on,
        )

    def get(self, task_id):
        return self._manager.get(task_id)

    def history(self, task_id):
        return self._manager.history(task_id)

    def list_tasks(self, state=None):
        return self._manager.list_prioritized(state)

    def plan_task(self, task_id):
        return self._manager.transition(
            task_id,
            State.PLANNED,
            expected_state=State.CREATED,
        )

    async def request_approval(self, task_id):
        return await self._approval.request_approval(
            task_id
        )

    def pending(self):
        return self._queue.pending()

    def blocked(self):
        return self._queue.blocked()

    def running(self):
        return self._queue.running()

    def claim_next(self):
        return self._queue.claim_next()

    def mark_review_required(self, task_id):
        return self._manager.transition(
            task_id,
            State.REVIEW_REQUIRED,
            expected_state=State.RUNNING,
        )

    def fail_task(self, task_id, reason):
        return self._manager.transition(
            task_id,
            State.FAILED,
            expected_state=State.RUNNING,
            reason=reason,
        )

    def cancel_task(self, task_id, reason=None):
        task = self._manager.get(task_id)

        return self._manager.transition(
            task_id,
            State.CANCELLED,
            expected_state=task.state,
            reason=reason,
        )
