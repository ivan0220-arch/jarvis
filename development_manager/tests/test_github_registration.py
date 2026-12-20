from development_manager.core.tool import ToolRegistry
from development_manager.integrations.github_tool import GitHubTool
from development_manager.security.approval_system import ApprovalSystem
from development_manager.tools import register_all_tools


def test_github_tool_registered_when_enabled():
    registry = ToolRegistry()
    approval = ApprovalSystem()

    register_all_tools(
        registry,
        approval_system=approval,
        github_enabled=True,
    )

    assert isinstance(registry.get("github"), GitHubTool)
    assert registry.get("github").approval_system is approval


def test_github_tool_not_registered_by_default():
    registry = ToolRegistry()

    register_all_tools(registry)

    assert "github" not in registry.names()
