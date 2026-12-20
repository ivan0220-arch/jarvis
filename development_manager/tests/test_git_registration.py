import subprocess

from development_manager.core.tool import ToolRegistry
from development_manager.version_control import GitTool, register_git_tool


def test_register_git_tool(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)

    registry = ToolRegistry()
    tool = register_git_tool(registry, tmp_path)

    assert isinstance(tool, GitTool)
    assert registry.get("git") is tool
    assert "git" in registry.names()

def test_register_git_tool_with_approval(tmp_path):
    import subprocess

    from development_manager.security.approval_system import ApprovalSystem

    subprocess.run(
        ["git", "init"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )

    registry = ToolRegistry()
    approval = ApprovalSystem()
    tool = register_git_tool(
        registry,
        tmp_path,
        approval_system=approval,
    )

    assert registry.get("git") is tool
    assert tool.approval_system is approval
