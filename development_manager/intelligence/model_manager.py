from __future__ import annotations

import asyncio
import hashlib
import json

from dataclasses import dataclass, field, replace

from development_manager.core.tool import ToolResult
from development_manager.intelligence.model_catalog import ModelExecutionMode
from development_manager.intelligence.model_selection import ModelSelectionRequest
from development_manager.intelligence.model_context import (
    ModelContextError, ContextRole,
)
from development_manager.intelligence.model_queue import (
    ModelQueuePriority, ModelQueueError,
)


@dataclass(frozen=True, slots=True)
class ExternalModelApproval:
    task_id: str
    model_id: str
    revision: int
    digest: str
    prompt: str = field(repr=False)
    system: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ModelManagerResult:
    tool_result: ToolResult
    model_id: str | None = None
    context_saved: bool = False
    context_error: str | None = None


class ModelManagerService:
    def __init__(
        self,
        *,
        selector,
        router,
        queue,
        contexts,
        performance,
        resource_supplier,
        external_approval=None,
    ):
        self._selector = selector
        self._router = router
        self._queue = queue
        self._contexts = contexts
        self._performance = performance
        self._resource_supplier = resource_supplier
        self._external_approval = external_approval
        self._active_tasks = set()

    @staticmethod
    def _failure(error, model_id=None):
        return ModelManagerResult(
            ToolResult(tool="llm", success=False, error=error),
            model_id=model_id,
        )

    async def execute(
        self,
        task_id: str,
        request: ModelSelectionRequest,
        *,
        system: str = "",
        agent: str = "unknown",
        priority: ModelQueuePriority = ModelQueuePriority.NORMAL,
    ) -> ModelManagerResult:
        if not isinstance(request, ModelSelectionRequest):
            return self._failure("Invalid selection request")

        if not isinstance(system, str):
            return self._failure("Invalid system prompt")

        try:
            snapshot = self._contexts.get(task_id)
        except ModelContextError:
            return self._failure("Task context unavailable")

        if task_id in self._active_tasks:
            return self._failure("Task already executing")

        self._active_tasks.add(task_id)

        try:
            return await self._execute(
                snapshot, request, system, agent, priority
            )

        finally:
            self._active_tasks.discard(task_id)

    async def _execute(self, snapshot, request, system, agent, priority):
        task_id = snapshot.task_id

        try:
            prompt = self._contexts.build_prompt(task_id)

            if self._contexts.get(task_id) is not snapshot:
                return self._failure("Task context changed")

            if prompt.omitted_messages:
                return self._failure("Context requires compaction review")

            estimated = (
                len(prompt.text.encode("utf-8"))
                + len(system.encode("utf-8"))
                + 4352
            )

            request = replace(
                request,
                context_tokens=max(request.context_tokens, estimated),
            )

            resources = await asyncio.to_thread(self._resource_supplier)
            selection = self._selector.select(request, resources)

        except Exception:
            return self._failure("Model preparation failed")

        if selection is None:
            return self._failure("No suitable model available")

        mid = selection.model_id

        if selection.spec.mode == ModelExecutionMode.REMOTE:
            return self._failure("Remote runtime unavailable", mid)

        if selection.spec.mode == ModelExecutionMode.CLOUD:
            if self._external_approval is None:
                return self._failure("External approval required", mid)

            digest = hashlib.sha256(
                json.dumps([
                    task_id, mid, snapshot.revision, prompt.text, system
                ]).encode("utf-8")
            ).hexdigest()

            approval = ExternalModelApproval(
                task_id=task_id,
                model_id=mid,
                revision=snapshot.revision,
                digest=digest,
                prompt=prompt.text,
                system=system,
            )

            try:
                granted = await self._external_approval(approval)

            except Exception:
                return self._failure("External approval failed", mid)

            if granted is not True:
                return self._failure("External execution denied", mid)

        async def operation():
            resources = await asyncio.to_thread(self._resource_supplier)

            if self._contexts.get(task_id) is not snapshot:
                return ToolResult(
                    tool="llm",
                    success=False,
                    error="Task context changed",
                )

            return await self._performance.measure(
                mid,
                lambda: self._router.execute(
                    request,
                    resources,
                    prompt=prompt.text,
                    system=system,
                    agent=agent,
                    task_id=task_id,
                    expected_selection=selection,
                ),
            )

        try:
            result = await self._queue.submit(
                mid, operation, priority=priority
            )

        except ModelQueueError:
            return self._failure("Model queue unavailable", mid)

        except Exception:
            return self._failure("Model execution failed", mid)

        if not result.success:
            return ModelManagerResult(result, mid)

        try:
            text = result.output["text"]

            self._contexts.append(
                task_id,
                ContextRole.ASSISTANT,
                text,
                model_id=mid,
                expected_snapshot=snapshot,
            )

        except (ModelContextError, TypeError, KeyError):
            return ModelManagerResult(
                result, mid,
                context_saved=False,
                context_error="Result could not be saved to context",
            )

        return ModelManagerResult(
            result, mid, context_saved=True
        )
