from __future__ import annotations

from development_manager.core.tool import (
    ToolRegistry, ToolRequest, ToolResult,
)
from development_manager.intelligence.model_adapter import LocalEchoAdapter
from development_manager.intelligence.model_catalog import ModelExecutionMode
from development_manager.intelligence.model_registry import (
    ModelRegistry, ModelRegistryError,
)
from development_manager.intelligence.model_availability import ModelAvailabilityMonitor
from development_manager.intelligence.model_selection import (
    ModelSelector, ModelSelectionRequest,
)
from development_manager.intelligence.resource_detection import ResourceSnapshot
from development_manager.tools.llm_tool import LLMTool


class ModelRouter:
    def __init__(
        self,
        selector: ModelSelector,
        registry: ModelRegistry,
        availability: ModelAvailabilityMonitor,
        tools: ToolRegistry,
        routes: dict[str, str],
    ) -> None:
        self._selector = selector
        self._registry = registry
        self._availability = availability
        self._tools = tools
        self._routes = dict(routes)

    @staticmethod
    def _failure(error: str) -> ToolResult:
        return ToolResult(
            tool="llm",
            success=False,
            error=error,
        )

    async def execute(
        self,
        request: ModelSelectionRequest,
        resources: ResourceSnapshot,
        *,
        prompt: str,
        system: str = "",
        agent: str = "unknown",
        task_id: str = "",
        timeout: float = 180.0,
        expected_selection=None,
    ) -> ToolResult:
        if not isinstance(prompt, str) or not prompt.strip():
            return self._failure("Invalid prompt")

        if not isinstance(system, str):
            return self._failure("Invalid system prompt")

        selection = self._selector.select(request, resources)
        if expected_selection is not None and selection != expected_selection:
            return self._failure("Model selection changed")


        if selection is None:
            return self._failure("No suitable model available")

        model_id = selection.model_id
        provider = self._routes.get(model_id)

        if provider not in {"default", "openai"}:
            return self._failure("Model route is not configured")

        try:
            binding = self._registry.get(model_id)
            tool = self._tools.get("llm")

            if not self._availability.get_status(model_id).available:
                return self._failure("Model is no longer available")

            if self._registry.get(model_id) is not binding:
                return self._failure("Model binding changed")

        except (KeyError, ModelRegistryError):
            return self._failure("Model route is unavailable")

        if not isinstance(tool, LLMTool):
            return self._failure("Invalid LLM execution tool")

        mode = selection.spec.mode

        if mode == ModelExecutionMode.REMOTE:
            return self._failure("Remote execution is not configured")

        if (
            mode == ModelExecutionMode.LOCAL
            and type(binding.adapter) is not LocalEchoAdapter
        ):
            return self._failure("Local runtime is not configured")

        if not tool.accepts_route(
            provider,
            binding.adapter,
            require_reservation=mode == ModelExecutionMode.CLOUD,
        ):
            return self._failure("Unsafe or mismatched model route")

        return await self._tools.execute(
            ToolRequest(
                name="llm",
                arguments={
                    "prompt": prompt,
                    "provider": provider,
                },
                context={
                    "instructions": system,
                    "agent": agent,
                    "task_id": task_id,
                },
            ),
            timeout=timeout,
        )
