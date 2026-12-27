from __future__ import annotations

from development_manager.core.tool import (
    Tool,
    ToolRequest,
    ToolResult,
)

from development_manager.core.secret_masker import (
    mask_secrets,
)

from development_manager.security.path_policy import (
    FileAccessPolicy,
)

from development_manager.intelligence.project_analysis_service import (
    ProjectAnalysisService,
    ProjectAnalysisError,
)


class ProjectCodeAnalysisTool(Tool):
    name = "project_code_analysis"

    def __init__(self, policy: FileAccessPolicy):
        self._service = ProjectAnalysisService(policy)

    async def run(
        self,
        request: ToolRequest,
    ) -> ToolResult:
        root = request.arguments.get("root", ".")

        if not isinstance(root, str):
            return ToolResult(
                tool=self.name,
                success=False,
                error="Invalid project root",
            )

        try:
            report = await self._service.analyze(root)

        except (ProjectAnalysisError, ValueError, OSError) as exc:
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
