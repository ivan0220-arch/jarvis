from __future__ import annotations

from dataclasses import dataclass

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)
from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)


@dataclass(frozen=True, slots=True)
class DevelopmentRecoveryResult:
    failed: tuple[str, ...] = ()
    cancelled: tuple[str, ...] = ()
    review_required: tuple[str, ...] = ()

    @property
    def recovered_count(self) -> int:
        return len(self.failed) + len(self.cancelled)


class DevelopmentTaskRecovery:
    def __init__(
        self,
        manager: DevelopmentTaskManager,
    ) -> None:
        self._manager = manager

    def recover(self) -> DevelopmentRecoveryResult:
        failed = []
        cancelled = []
        review_required = []

        for task in self._manager.list_tasks():
            if task.state == State.REVIEW_REQUIRED:
                review_required.append(task.task_id)
                continue

            if task.state == State.RUNNING:
                target = State.FAILED
                reason = "Execution interrupted before recovery"
                recovered = failed

            elif task.state == State.APPROVED:
                target = State.CANCELLED
                reason = "Previous approval invalidated after restart"
                recovered = cancelled

            else:
                continue

            try:
                self._manager.transition(
                    task.task_id,
                    target,
                    expected_state=task.state,
                    reason=reason,
                )

            except DevelopmentTaskError:
                current = self._manager.get(task.task_id)

                if current.state != task.state:
                    continue

                raise

            recovered.append(task.task_id)

        return DevelopmentRecoveryResult(
            failed=tuple(failed),
            cancelled=tuple(cancelled),
            review_required=tuple(review_required),
        )
