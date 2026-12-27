from pathlib import Path

from development_manager.core.tool import ToolRegistry
from development_manager.security.approval_system import ApprovalSystem
from development_manager.tools.deterministic import (
    DependencyGraphTool,
    EchoTool,
    ProjectScanTool,
    PythonSyntaxCheckTool,
    register_all_tools as _register_deterministic_tools,
)
from development_manager.tools.llm_tool import LLMTool
from development_manager.tools.code_analysis_tool import CodeAnalysisTool
from development_manager.tools.project_code_analysis_tool import ProjectCodeAnalysisTool
from development_manager.security.path_policy import FileAccessPolicy
from development_manager.tools.time_tool import TimeTool
from development_manager.tools.scheduler_tool import SchedulerTool
from development_manager.tools.windows_client import WindowsClientTool
from development_manager.tools.vision import VisionTool, WebcamCaptureTool
from development_manager.version_control import register_git_tool
from development_manager.integrations import register_github_tool

__all__ = [
    "EchoTool",
    "PythonSyntaxCheckTool",
    "ProjectScanTool",
    "DependencyGraphTool",
    "TimeTool",
    "SchedulerTool",
    "LLMTool",
    "CodeAnalysisTool",
    "WindowsClientTool",
    "VisionTool",
    "WebcamCaptureTool",
    "register_all_tools",
]


def register_all_tools(
    registry: ToolRegistry,
    *,
    repo_path: str | Path | None = None,
    approval_system: ApprovalSystem | None = None,
    github_enabled: bool = False,
    llm_tool: LLMTool | None = None,
    code_analysis_enabled: bool = False,
) -> None:
    """Register standard tools and optional Git/GitHub integrations."""
    _register_deterministic_tools(registry)
    registry.register(TimeTool())
    registry.register(SchedulerTool())
    registry.register(WindowsClientTool(approval_system=approval_system))
    registry.register(VisionTool())
    registry.register(WebcamCaptureTool(approval_system=approval_system))

    if code_analysis_enabled:
        registry.register(CodeAnalysisTool())
        registry.register(
            ProjectCodeAnalysisTool(
                policy=FileAccessPolicy(Path.cwd())
            )
        )

    if llm_tool is not None:
        registry.register(llm_tool)

    if repo_path is not None:
        register_git_tool(
            registry,
            repo_path,
            approval_system=approval_system,
        )

    if github_enabled:
        register_github_tool(
            registry,
            approval_system=approval_system,
        )
