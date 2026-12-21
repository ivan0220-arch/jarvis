from __future__ import annotations

from abc import abstractmethod
from asyncio import Event, current_task
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from development_manager.core.base_component import BaseComponent
from development_manager.core.contracts import ComponentMetadata, ComponentState
from development_manager.core.exceptions import AgentError


@dataclass(slots=True)
class AgentTask:
    task_id: str
    description: str
    context: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


@dataclass(slots=True)
class AgentResult:
    agent_name: str
    task_id: str
    success: bool
    output: Any = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class BaseAgent(BaseComponent):
    def __init__(
        self,
        name: str,
        description: str,
        instructions: str,
    ) -> None:
        if not name.strip():
            raise AgentError("Agent name cannot be empty")

        if not instructions.strip():
            raise AgentError("Agent instructions cannot be empty")

        metadata = ComponentMetadata(
            name=name,
            version="0.1.0",
            description=description,
        )

        super().__init__(metadata=metadata)

        self.instructions = instructions
        self._task_history: deque[AgentResult] = deque(maxlen=1000)
        self._active_task_count = 0
        self._executing_tasks = {}
        self._idle = Event()
        self._idle.set()

    @property
    def task_history(self) -> tuple[AgentResult, ...]:
        return tuple(self._task_history)

    @property
    def active_task_count(self) -> int:
        return self._active_task_count

    async def stop(self) -> None:
        if current_task() in self._executing_tasks:
            raise AgentError("Cannot stop agent from its own active task")

        await super().stop()

    async def _before_stop(self) -> None:
        await self._idle.wait()

    async def execute(self, task: AgentTask) -> AgentResult:
        if not task.description.strip():
            raise AgentError("Task description cannot be empty")

        if self.state != ComponentState.RUNNING:
            raise AgentError(
                f"Agent is not running: {self.metadata.name} "
                f"(state={self.state.value})"
            )

        running_task = current_task()

        self._active_task_count += 1
        self._idle.clear()

        self._executing_tasks[running_task] = (
            self._executing_tasks.get(running_task, 0) + 1
        )

        try:
            return await self._execute_task(task)

        finally:
            self._active_task_count -= 1

            remaining = self._executing_tasks[running_task] - 1

            if remaining:
                self._executing_tasks[running_task] = remaining
            else:
                del self._executing_tasks[running_task]

            if self._active_task_count == 0:
                self._idle.set()

    async def _execute_task(self, task: AgentTask) -> AgentResult:
        started_at = datetime.now(timezone.utc)

        try:
            output = await self.process_task(task)

            result = self._build_task_result(
                task, output, started_at
            )

        except Exception as exc:
            result = AgentResult(
                agent_name=self.metadata.name,
                task_id=task.task_id,
                success=False,
                error=str(exc),
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
            )

            self._logger.exception(
                "Agent %s failed to execute task %s",
                self.metadata.name,
                task.task_id,
            )

        self._task_history.append(result)
        return result

    def _build_task_result(
        self,
        task: AgentTask,
        output: Any,
        started_at: datetime,
    ) -> AgentResult:
        return AgentResult(
            agent_name=self.metadata.name,
            task_id=task.task_id,
            success=True,
            output=output,
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
        )

    @abstractmethod
    async def process_task(self, task: AgentTask) -> Any:
        raise NotImplementedError