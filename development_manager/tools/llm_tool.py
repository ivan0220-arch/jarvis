from __future__ import annotations

from development_manager.core.tool import Tool, ToolRequest, ToolResult


class LLMTool(Tool):
    """Инструмент вызова LLM через ModelAdapter с учётом бюджета."""

    name = "llm"

    def __init__(
        self,
        adapter,
        tracker=None,
        daily_budget_usd: float | None = None,
    ) -> None:
        self._adapter = adapter
        self._tracker = tracker
        self._daily_budget_usd = daily_budget_usd

    async def run(self, request: ToolRequest) -> ToolResult:
        prompt = request.arguments.get("prompt")
        if not prompt:
            return ToolResult(
                tool=self.name,
                success=False,
                error="argument 'prompt' is required",
            )

        if self._tracker is not None and self._daily_budget_usd is not None:
            spent = self._tracker.total_cost(days=1)
            if spent >= self._daily_budget_usd:
                return ToolResult(
                    tool=self.name,
                    success=False,
                    error=(
                        f"Daily budget ${self._daily_budget_usd:.2f} exceeded "
                        f"(spent ${spent:.4f}). Try again tomorrow."
                    ),
                )

        system = request.context.get("instructions", "")

        try:
            response = await self._adapter.complete(
                prompt=prompt, system=system
            )
        except Exception as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        if self._tracker is not None:
            try:
                self._tracker.record(
                    agent=request.context.get("agent", "unknown"),
                    model=response.model,
                    tokens_in=response.tokens_in,
                    tokens_out=response.tokens_out,
                    task_id=request.context.get("task_id", ""),
                )
            except Exception:
                pass

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "text": response.text,
                "model": response.model,
                "tokens_in": response.tokens_in,
                "tokens_out": response.tokens_out,
            },
        )
