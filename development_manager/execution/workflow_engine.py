
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from development_manager.agents.base_agent import AgentResult, AgentTask
from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event
from development_manager.core.event_types import EventType
from development_manager.core.exceptions import WorkflowError
from development_manager.core.orchestrator import Orchestrator


@dataclass(slots=True)
class WorkflowStep:
    agent_name: str
    task: AgentTask
    depends_on: tuple[str, ...] = ()
    requires_approval: bool = False
    result: AgentResult | None = None


@dataclass(slots=True)
class Workflow:
    workflow_id: str
    steps: list[WorkflowStep] = field(default_factory=list)


@dataclass(slots=True)
class WorkflowResult:
    workflow_id: str
    success: bool
    started_at: datetime
    completed_at: datetime
    results: dict[str, AgentResult] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "success": self.success,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat(),
            "error": self.error,
            "results": {
                task_id: {
                    "agent": result.agent_name,
                    "success": result.success,
                    "output": result.output,
                    "error": result.error,
                }
                for task_id, result in self.results.items()
            },
        }


class WorkflowEngine:
    """Executes workflow steps with dependency and timeout handling."""

    def __init__(
        self,
        orchestrator: Orchestrator,
        timeout_seconds: float = 1800.0,
        knowledge_base=None,
        approval_system=None,
        feedback_store=None,
        event_bus: EventBus | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise WorkflowError("timeout_seconds must be greater than zero")

        self._orchestrator = orchestrator
        self._timeout = timeout_seconds
        self._knowledge_base = knowledge_base
        self._approval_system = approval_system
        self._feedback_store = feedback_store
        self._event_bus = event_bus
        self._logger = logging.getLogger("development_manager.workflow_engine")

    async def _publish_event(
        self,
        event_type: EventType,
        payload: dict[str, Any],
    ) -> None:
        if self._event_bus is None:
            return

        try:
            await self._event_bus.publish(
                Event(
                    name=event_type.value,
                    payload=payload,
                    source="workflow_engine",
                )
            )
        except Exception:
            self._logger.exception(
                "Failed to publish workflow event: %s",
                event_type.value,
            )

    async def run(self, workflow: Workflow) -> WorkflowResult:
        started_at = datetime.now(timezone.utc)
        done: dict[str, AgentResult] = {}
        current_step: WorkflowStep | None = None
        terminal_started = False

        await self._publish_event(
            EventType.WORKFLOW_STARTED,
            {
                "workflow_id": workflow.workflow_id,
                "steps_count": len(workflow.steps),
            },
        )

        try:
            for step in workflow.steps:
                current_step = step

                await self._publish_event(
                    EventType.TASK_STARTED,
                    {
                        "workflow_id": workflow.workflow_id,
                        "task_id": step.task.task_id,
                        "agent": step.agent_name,
                        "description": step.task.description,
                    },
                )

                try:
                    self._check_dependencies(step, done)
                    await self._ensure_approved(step)

                    result = await self._execute_step(step)
                    step.result = result
                    done[step.task.task_id] = result

                    self._persist(step, result)

                    if not result.success:
                        self._record_failure(
                            step,
                            result.error or "agent failed",
                        )
                        raise WorkflowError(
                            f"Step '{step.task.task_id}' failed: "
                            f"{result.error}"
                        )

                    await self._publish_event(
                        EventType.TASK_COMPLETED,
                        {
                            "workflow_id": workflow.workflow_id,
                            "task_id": step.task.task_id,
                            "agent": step.agent_name,
                            "success": True,
                        },
                    )

                except WorkflowError as exc:
                    await self._publish_event(
                        EventType.TASK_FAILED,
                        {
                            "workflow_id": workflow.workflow_id,
                            "task_id": step.task.task_id,
                            "agent": step.agent_name,
                            "error": str(exc),
                        },
                    )
                    raise

            completed_at = datetime.now(timezone.utc)
            terminal_started = True

            await self._publish_event(
                EventType.WORKFLOW_COMPLETED,
                {
                    "workflow_id": workflow.workflow_id,
                    "success": True,
                    "tasks_completed": len(done),
                },
            )

            return WorkflowResult(
                workflow_id=workflow.workflow_id,
                success=True,
                started_at=started_at,
                completed_at=completed_at,
                results=done,
            )

        except asyncio.CancelledError:
            if not terminal_started:
                cancelled_task_id = None

                if (
                    current_step is not None
                    and current_step.task.task_id not in done
                ):
                    cancelled_task_id = current_step.task.task_id

                    await self._publish_event(
                        EventType.TASK_CANCELLED,
                        {
                            "workflow_id": workflow.workflow_id,
                            "task_id": cancelled_task_id,
                            "agent": current_step.agent_name,
                            "reason": "execution cancelled",
                        },
                    )

                await self._publish_event(
                    EventType.WORKFLOW_CANCELLED,
                    {
                        "workflow_id": workflow.workflow_id,
                        "cancelled_task_id": cancelled_task_id,
                        "tasks_completed": len(done),
                    },
                )

            raise

        except WorkflowError as exc:
            self._logger.warning(
                "Workflow failed: workflow_id=%s task_id=%s error_type=%s",
                workflow.workflow_id,
                current_step.task.task_id if current_step else None,
                type(exc).__name__,
            )

            await self._publish_event(
                EventType.WORKFLOW_FAILED,
                {
                    "workflow_id": workflow.workflow_id,
                    "error": str(exc),
                    "failed_task_id": (
                        current_step.task.task_id
                        if current_step is not None
                        else None
                    ),
                },
            )

            return WorkflowResult(
                workflow_id=workflow.workflow_id,
                success=False,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                results=done,
                error=str(exc),
            )

    def _check_dependencies(
        self,
        step: WorkflowStep,
        done: dict[str, AgentResult],
    ) -> None:
        for dep in step.depends_on:
            if dep not in done:
                raise WorkflowError(
                    f"Step '{step.task.task_id}' depends on unfinished '{dep}'"
                )

            dep_result = done[dep]
            if not dep_result.success:
                raise WorkflowError(
                    f"Step '{step.task.task_id}' blocked: "
                    f"dependency '{dep}' failed"
                )

    async def _ensure_approved(self, step: WorkflowStep) -> None:
        requires = step.requires_approval

        if not requires:
            try:
                agent = self._orchestrator.agent_registry.get(step.agent_name)
                requires = bool(
                    getattr(agent, "requires_approval_tools", False)
                )
            except Exception:
                requires = False

        if not requires:
            return

        if self._approval_system is None:
            raise WorkflowError(
                f"Step '{step.task.task_id}' requires approval, "
                "but no ApprovalSystem configured"
            )

        from development_manager.security.approval_system import (
            ApprovalDecision,
        )

        decision = await self._approval_system.request(
            reason=f"Step '{step.task.task_id}': {step.task.description}",
            step_id=step.task.task_id,
        )

        if decision != ApprovalDecision.GRANTED:
            self._record_failure(
                step,
                f"rejected by approval system (decision={decision.value})",
            )
            raise WorkflowError(
                f"Step '{step.task.task_id}' rejected by approval system "
                f"(decision={decision.value})"
            )

    async def _execute_step(self, step: WorkflowStep) -> AgentResult:
        try:
            result = await asyncio.wait_for(
                self._orchestrator.execute_task(step.agent_name, step.task),
                timeout=self._timeout,
            )
        except asyncio.TimeoutError as exc:
            self._logger.warning(
                "Workflow task timed out: task_id=%s timeout_seconds=%s",
                step.task.task_id,
                self._timeout,
            )

            error_text = (
                f"Step '{step.task.task_id}' timed out after {self._timeout}s"
            )
            self._persist_failed_execution(step, error_text)
            self._record_failure(step, f"timeout after {self._timeout}s")
            raise WorkflowError(error_text) from exc

        output = result.output

        if isinstance(output, dict) and output.get("success") is False:
            error_text = str(output.get("error") or "tool failed")
            self._persist_failed_execution(
                step,
                error_text,
                output=result.output,
            )
            self._record_failure(step, error_text)
            raise WorkflowError(
                f"Step '{step.task.task_id}' tool failed: {error_text}"
            )

        return result

    def _persist_failed_execution(
        self,
        step: WorkflowStep,
        error_text: str,
        output: Any = None,
    ) -> None:
        if self._knowledge_base is None:
            return

        try:
            self._knowledge_base.record_task(
                task_id=step.task.task_id,
                agent=step.agent_name,
                description=step.task.description,
                success=False,
                output=output,
                error=error_text,
            )
        except Exception:
            self._logger.exception(
                "Failed to persist unsuccessful task %s to KnowledgeBase",
                step.task.task_id,
            )

    def _persist(self, step: WorkflowStep, result: AgentResult) -> None:
        if self._knowledge_base is None:
            return

        try:
            self._knowledge_base.record_task(
                task_id=step.task.task_id,
                agent=result.agent_name,
                description=step.task.description,
                success=result.success,
                output=result.output,
                error=result.error,
            )
        except Exception:
            self._logger.exception(
                "Failed to persist task %s to KnowledgeBase",
                step.task.task_id,
            )

    def _record_failure(self, step: WorkflowStep, error_text: str) -> None:
        """Record automatic feedback when a workflow step fails."""
        if self._feedback_store is None:
            return

        try:
            self._feedback_store.add(
                task_id=step.task.task_id,
                is_correct=False,
                comment=f"auto: {error_text}"[:200],
                source="auto",
            )
        except Exception:
            self._logger.exception(
                "Failed to record auto-feedback for task %s",
                step.task.task_id,
            )
