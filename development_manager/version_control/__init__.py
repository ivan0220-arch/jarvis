from pathlib import Path

from development_manager.core.tool import ToolRegistry
from development_manager.security.approval_system import ApprovalSystem
from development_manager.version_control.git_tool import GitTool


def register_git_tool(
    registry: ToolRegistry,
    repo_path: str | Path,
    approval_system: ApprovalSystem | None = None,
) -> GitTool:
    tool = GitTool(
        str(repo_path),
        approval_system=approval_system,
    )
    registry.register(tool)
    return tool


__all__ = ["GitTool", "register_git_tool"]
