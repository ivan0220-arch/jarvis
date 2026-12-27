from __future__ import annotations

from threading import RLock

from development_manager.execution.development_task import (
    DevelopmentTask,
    DevelopmentTaskState,
    DevelopmentTaskPriority,
    DevelopmentTaskError,
)
from development_manager.execution.development_task_storage import (
    DevelopmentTaskStorage,
)


class DevelopmentTaskManager:
    def __init__(
        self,
        storage: DevelopmentTaskStorage | None = None,
    ) -> None:
        self._storage = storage
        self._tasks: dict[str, DevelopmentTask] = {}
        self._history: dict[str, list[DevelopmentTask]] = {}
        self._lock = RLock()

    def create(
        self,
        title: str,
        description: str,
        acceptance_criteria: tuple[str, ...],
        *,
        priority: DevelopmentTaskPriority = DevelopmentTaskPriority.NORMAL,
        depends_on: tuple[str, ...] = (),
    ) -> DevelopmentTask:
        task = DevelopmentTask(
            title=title,
            description=description,
            acceptance_criteria=acceptance_criteria,
            priority=priority,
            depends_on=depends_on,
        )

        if self._storage is not None:
            return self._storage.create(task)

        with self._lock:
            if task.task_id in self._tasks:
                raise DevelopmentTaskError(
                    "Duplicate development task ID"
                )

            for dependency_id in task.depends_on:
                self.get(dependency_id)

            self._tasks[task.task_id] = task
            self._history[task.task_id] = [task]

        return task

    def get(self, task_id: str) -> DevelopmentTask:
        if self._storage is not None:
            return self._storage.get(task_id)

        with self._lock:
            task = self._tasks.get(task_id)

            if task is None:
                raise DevelopmentTaskError(
                    f"Development task not found: {task_id}"
                )

            return task

    def list_tasks(
        self,
        state: DevelopmentTaskState | None = None,
    ) -> tuple[DevelopmentTask, ...]:
        if self._storage is not None:
            return self._storage.list_tasks(state)

        with self._lock:
            return tuple(
                task
                for task in self._tasks.values()
                if state is None or task.state == state
            )

    def transition(
        self,
        task_id: str,
        next_state: DevelopmentTaskState,
        *,
        expected_state: DevelopmentTaskState,
        reason: str | None = None,
    ) -> DevelopmentTask:
        if self._storage is not None:
            return self._storage.transition(
                task_id,
                next_state,
                expected_state=expected_state,
                reason=reason,
            )

        with self._lock:
            current = self.get(task_id)

            if current.state != expected_state:
                raise DevelopmentTaskError(
                    f"Task state conflict: expected "
                    f"{expected_state}, actual {current.state}"
                )

            if next_state == DevelopmentTaskState.RUNNING:
                for dependency_id in current.depends_on:
                    dependency = self.get(dependency_id)

                    if dependency.state != DevelopmentTaskState.COMPLETED:
                        raise DevelopmentTaskError(
                            f"Unfinished dependency: {dependency_id}"
                        )

            updated = current.transition(
                next_state,
                reason=reason,
            )

            self._tasks[task_id] = updated
            self._history[task_id].append(updated)

            return updated

    def history(
        self,
        task_id: str,
    ) -> tuple[DevelopmentTask, ...]:
        if self._storage is not None:
            return self._storage.history(task_id)

        with self._lock:
            self.get(task_id)
            return tuple(self._history[task_id])

    def count(
        self,
        state: DevelopmentTaskState | None = None,
    ) -> int:
        return len(self.list_tasks(state))


    def list_prioritized(
        self,
        state: DevelopmentTaskState | None = None,
    ) -> tuple[DevelopmentTask, ...]:
        return tuple(sorted(
            self.list_tasks(state),
            key=lambda task: task.priority,
            reverse=True,
        ))


    def dependencies_satisfied(self, task_id: str) -> bool:
        task = self.get(task_id)

        return all(
            self.get(dependency_id).state
            == DevelopmentTaskState.COMPLETED
            for dependency_id in task.depends_on
        )
