from __future__ import annotations

import asyncio
import logging
import math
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
        self._logger = logging.getLogger(
            "development_manager.tool_registry"
        )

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

    async def execute(
        self,
        request: ToolRequest,
        *,
        timeout: float | None = None,
    ) -> ToolResult:
        if not isinstance(request, ToolRequest):
            return ToolResult(
                tool="<invalid>",
                success=False,
                error="Expected ToolRequest",
            )

        name = request.name

        if not isinstance(name, str) or not name.strip():
            return ToolResult(
                tool="<invalid>",
                success=False,
                error="Tool name cannot be empty",
            )

        def failure(
            error: str,
            *,
            reason: str = "invalid request or result",
            level: int = logging.WARNING,
        ) -> ToolResult:
            self._logger.log(
                level,
                "Tool execution failed: tool=%s reason=%s",
                name,
                reason,
            )

            return ToolResult(
                tool=name,
                success=False,
                error=error,
            )

        if not isinstance(request.arguments, dict):
            return failure("Tool arguments must be a dictionary")

        if not isinstance(request.context, dict):
            return failure("Tool context must be a dictionary")

        seconds = None

        if timeout is not None:
            if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
                return failure("Timeout must be a positive finite number")

            try:
                seconds = float(timeout)
            except (ValueError, OverflowError):
                return failure("Invalid timeout")

            if not math.isfinite(seconds) or seconds <= 0:
                return failure("Timeout must be a positive finite number")

        try:
            tool = self.get(name)
        except KeyError as exc:
            return failure(str(exc), reason="unknown tool")

        timer = None

        try:
            if seconds is None:
                result = await tool.run(request)
            else:
                timer = asyncio.timeout(seconds)

                async with timer:
                    result = await tool.run(request)

        except asyncio.CancelledError:
            raise

        except TimeoutError as exc:
            if timer is not None and timer.expired():
                return failure(f"Tool execution timeout after {seconds}s", reason="timeout")

            return failure(
                str(exc) or type(exc).__name__,
                reason=type(exc).__name__,
                level=logging.ERROR,
            )

        except Exception as exc:
            return failure(
                str(exc) or type(exc).__name__,
                reason=type(exc).__name__,
                level=logging.ERROR,
            )

        if timer is not None and timer.expired():
            return failure(f"Tool execution timeout after {seconds}s", reason="timeout")

        if not isinstance(result, ToolResult):
            return failure("Tool returned an invalid result")

        if result.tool != name:
            return failure("Tool result name does not match request")

        if not isinstance(result.success, bool):
            return failure("Tool result success must be a boolean")

        if not result.success:
            self._logger.warning(
                "Tool execution failed: tool=%s reason=reported failure",
                name,
            )

        return result
