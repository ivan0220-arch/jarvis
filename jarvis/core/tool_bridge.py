from __future__ import annotations

from typing import Any

from development_manager.core.tool import (
    ToolRegistry,
    ToolRequest,
)


class JarvisToolBridge:
    """Мост между JARVIS и ToolRegistry.

    Позволяет вызывать инструменты как команды JARVIS,
    не меняя JarvisEngine.
    """

    def __init__(self, tools: ToolRegistry) -> None:
        self._tools = tools

    @property
    def tools(self) -> ToolRegistry:
        return self._tools

    def list_tools(self) -> tuple[str, ...]:
        return self._tools.names()

    async def call(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            self._tools.get(tool_name)
        except KeyError as exc:
            return {
                "success": False,
                "error": str(exc),
                "available_tools": self._tools.names(),
            }

        result = await self._tools.execute(
            ToolRequest(
                name=tool_name,
                arguments={} if arguments is None else arguments,
                context={"source": "jarvis"},
            )
        )

        return {
            "tool": result.tool,
            "success": result.success,
            "output": result.output,
            "error": result.error,
        }