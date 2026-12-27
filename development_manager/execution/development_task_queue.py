from __future__ import annotations

from collections.abc import Callable

from development_manager.execution.development_task import (
    DevelopmentTask,
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)
from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)


class DevelopmentTaskQueue:
    def __init__(
        self,
        manager: DevelopmentTaskManager,
        *,
        approval_check: Callable[[str], bool] | None = None,
    ) -> None:
        self._manager = manager
        self._approval_check = approval_check

    def _eligible(self, task: DevelopmentTask) -> bool:
        if (
            self._approval_check is not None
            and not self._approval_check(task.task_id)
        ):
            return False

        return self._manager.dependencies_satisfied(task.task_id)

    def pending(self) -> tuple[DevelopmentTask, ...]:
        return tuple(
            task
            for task in self._manager.list_prioritized(State.APPROVED)
            if self._eligible(task)
        )

    def blocked(self) -> tuple[DevelopmentTask, ...]:
        return tuple(
            task
            for task in self._manager.list_prioritized(State.APPROVED)
            if not self._eligible(task)
        )

    def count(self) -> int:
        return len(self.pending())

    def running(self) -> tuple[DevelopmentTask, ...]:
        return self._manager.list_prioritized(
            State.RUNNING
        )

    def peek(self) -> DevelopmentTask | None:
        tasks = self.pending()

        return tasks[0] if tasks else None

    def claim_next(self) -> DevelopmentTask | None:
        for task in self.pending():
            try:
                return self._manager.transition(
                    task.task_id,
                    State.RUNNING,
                    expected_state=State.APPROVED,
                )

            except DevelopmentTaskError:
                current = self._manager.get(task.task_id)

                if current.state != State.APPROVED:
                    continue

                raise

        return None
