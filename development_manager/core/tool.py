from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ToolRequest:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ToolResult:
    tool: str
    success: bool
    output: Any = None
    error: str | None = None


class Tool(ABC):
    """Универсальный инструмент. Не знает, детерминирован он
    или за ним стоит LLM."""

    name: str = "tool"

    @abstractmethod
    async def run(self, request: ToolRequest) -> ToolResult:
        ...


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if not isinstance(tool, Tool):
            raise TypeError(
                f"Expected Tool, got {type(tool).__name__}"
            )
        if tool.name in self._tools:
            raise ValueError(
                f"Tool already registered: {tool.name}"
            )
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"Tool not found: {name}")
        return tool

    def names(self) -> tuple[str, ...]:
        return tuple(self._tools.keys())