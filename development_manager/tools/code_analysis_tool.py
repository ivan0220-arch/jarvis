from __future__ import annotations

import asyncio

from development_manager.core.tool import (
    Tool,
    ToolRequest,
    ToolResult,
)

from development_manager.core.secret_masker import (
    mask_secrets,
)

from development_manager.intelligence.code_analysis_report import (
    CodeAnalysisEngine,
)


class CodeAnalysisTool(Tool):
    name = "code_analysis"

    def __init__(
        self,
        *,
        max_modules=500,
        max_total_chars=1_000_000,
    ):
        self._engine = CodeAnalysisEngine(
            max_modules=max_modules,
            max_total_chars=max_total_chars,
        )

    async def run(
        self,
        request: ToolRequest,
    ) -> ToolResult:
        sources = request.arguments.get("sources")

        if not isinstance(sources, dict):
            return ToolResult(
                tool=self.name,
                success=False,
                error="Sources must be a dictionary",
            )

        try:
            report = await asyncio.to_thread(
                self._engine.analyze,
                dict(sources),
            )

        except (ValueError, TypeError) as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=mask_secrets(str(exc)),
            )

        output = report.to_dict()

        output["analysis_complete"] = (
            not report.failed_modules
        )

        return ToolResult(
            tool=self.name,
            success=True,
            output=output,
        )
