from __future__ import annotations

import asyncio

from pathlib import Path

from development_manager.core.tool import ToolRequest

from development_manager.security.path_policy import (
    FileAccessPolicy,
)

from development_manager.tools.deterministic import (
    ProjectScanTool,
)

from development_manager.intelligence.code_analysis_report import (
    CodeAnalysisEngine,
    CodeAnalysisReport,
)


class ProjectAnalysisError(RuntimeError):
    pass


class ProjectAnalysisService:
    def __init__(
        self,
        policy: FileAccessPolicy,
        *,
        max_files: int = 2000,
        max_total_bytes: int = 8 * 1024 * 1024,
    ):
        self._scanner = ProjectScanTool(
            policy=policy,
            max_files=max_files,
            max_total_bytes=max_total_bytes,
            source_only=True,
        )

        self._engine = CodeAnalysisEngine(
            max_modules=max_files,
            max_total_chars=max_total_bytes,
        )

    def _analyze_sync(
        self,
        root: str | Path,
    ) -> CodeAnalysisReport:
        result = self._scanner._scan(
            ToolRequest(
                name="project_scan",
                arguments={"root": root},
            )
        )

        if not result.success:
            raise ProjectAnalysisError(
                result.error or "Project scan failed"
            )

        sources = result.output.get("sources")
        modules = result.output.get("modules")

        if (
            not isinstance(sources, dict)
            or not isinstance(modules, dict)
            or set(sources) != set(modules)
        ):
            raise ProjectAnalysisError(
                "Source snapshot incomplete"
            )

        return self._engine.analyze(sources)

    async def analyze(
        self,
        root: str | Path = ".",
    ) -> CodeAnalysisReport:
        return await asyncio.to_thread(
            self._analyze_sync,
            root,
        )
