from __future__ import annotations

from typing import Any

from development_manager.agents.base_agent import AgentTask, BaseAgent
from development_manager.core.exceptions import AgentError
from development_manager.core.tool import ToolRegistry, ToolRequest


class UniversalAgent(BaseAgent):
    """Агент, который выполняет задачу через инструмент из ToolRegistry.

    Не привязан к LLM: если в реестре есть детерминированный Tool —
    используется он. LLM подключается как ещё один Tool (LLMTool).

    Если tool_name не задан в context и default_tool=None, но есть
    recommender — агент спрашивает рекомендацию по истории задач.
    """

    def __init__(
        self,
        name: str,
        description: str,
        instructions: str,
        tools: ToolRegistry,
        default_tool: str | None = None,
        recommender=None,
    ) -> None:
        if not isinstance(tools, ToolRegistry):
            raise AgentError(
                f"Expected ToolRegistry, got {type(tools).__name__}"
            )

        super().__init__(
            name=name,
            description=description,
            instructions=instructions,
        )
        self._tools = tools
        self._default_tool = default_tool
        self._recommender = recommender

    async def on_initialize(self) -> None:
        self._logger.info(
            "%s initialized (tools=%s, default=%s, recommender=%s)",
            self.metadata.name,
            self._tools.names(),
            self._default_tool,
            self._recommender is not None,
        )

    async def on_start(self) -> None:
        self._logger.info("%s started", self.metadata.name)

    async def on_stop(self) -> None:
        self._logger.info("%s stopped", self.metadata.name)

    async def process_task(self, task: AgentTask) -> Any:
        tool_name = task.context.get("tool", self._default_tool)
        recommended = False

        if tool_name is None and self._recommender is not None:
            tool_name = self._recommender.recommend(
                task.description, self.metadata.name
            )
            recommended = tool_name is not None

        if tool_name is None:
            return {
                "agent": self.metadata.name,
                "task_id": task.task_id,
                "status": "no_tool_selected",
                "available_tools": self._tools.names(),
            }

        try:
            tool = self._tools.get(tool_name)
        except KeyError as exc:
            message = exc.args[0] if exc.args else str(exc)
            return {
                "agent": self.metadata.name,
                "task_id": task.task_id,
                "status": "tool_not_found",
                "tool": tool_name,
                "error": message,
                "recommended": recommended,
                "available_tools": self._tools.names(),
            }

        request = ToolRequest(
            name=tool_name,
            arguments=task.context.get("arguments", {}),
            context={
                "agent": self.metadata.name,
                "instructions": self.instructions,
                "task": task.description,
            },
        )

        result = await tool.run(request)

        return {
            "agent": self.metadata.name,
            "task_id": task.task_id,
            "tool": result.tool,
            "success": result.success,
            "output": result.output,
            "error": result.error,
            "recommended": recommended,
        }