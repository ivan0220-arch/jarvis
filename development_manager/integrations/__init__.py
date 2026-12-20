from development_manager.integrations.github_config import GitHubConfig
from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)
from development_manager.integrations.github_tool import GitHubTool


def register_github_tool(registry, approval_system=None):
    tool = GitHubTool(
        approval_system=approval_system,
    )
    registry.register(tool)
    return tool


__all__ = [
    "GitHubConfig",
    "GitHubService",
    "GitHubServiceError",
    "GitHubTool",
    "register_github_tool",
]
