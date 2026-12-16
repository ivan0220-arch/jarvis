from __future__ import annotations

from abc import abstractmethod
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from development_manager.core.base_component import BaseComponent
from development_manager.core.contracts import ComponentMetadata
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

    @property
    def task_history(self) -> tuple[AgentResult, ...]:
        return tuple(self._task_history)

    async def execute(self, task: AgentTask) -> AgentResult:
        if not task.description.strip():
            raise AgentError("Task description cannot be empty")

        started_at = datetime.now(timezone.utc)

        try:
            output = await self.process_task(task)

            result = AgentResult(
                agent_name=self.metadata.name,
                task_id=task.task_id,
                success=True,
                output=output,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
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

    @abstractmethod
    async def process_task(self, task: AgentTask) -> Any:
        raise NotImplementedError