import subprocess

import pytest

from development_manager.core.tool import ToolRequest
from development_manager.version_control.git_tool import GitTool


@pytest.fixture
def git_repo(tmp_path):
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "JARVIS Tests"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "jarvis-tests@example.com"], check=True)

    (tmp_path / "README.md").write_text("JARVIS test\n", encoding="utf-8")

    subprocess.run(["git", "-C", str(tmp_path), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "Initial commit"], check=True, capture_output=True)

    return tmp_path


@pytest.mark.asyncio
async def test_git_tool_status(git_repo):
    tool = GitTool(str(git_repo))
    result = await tool.run(ToolRequest(name="git", arguments={"operation": "status"}))

    assert result.success
    assert "README.md" not in result.output


@pytest.mark.asyncio
async def test_git_tool_branch(git_repo):
    tool = GitTool(str(git_repo))
    result = await tool.run(ToolRequest(name="git", arguments={"operation": "branch"}))

    assert result.success
    assert result.output in {"main", "master"}


@pytest.mark.asyncio
async def test_git_tool_branches(git_repo):
    tool = GitTool(str(git_repo))
    result = await tool.run(ToolRequest(name="git", arguments={"operation": "branches"}))

    assert result.success
    assert result.output


@pytest.mark.asyncio
async def test_git_tool_diff(git_repo):
    tool = GitTool(str(git_repo))
    (git_repo / "README.md").write_text("changed\n", encoding="utf-8")

    result = await tool.run(ToolRequest(name="git", arguments={"operation": "diff"}))

    assert result.success
    assert "changed" in result.output


@pytest.mark.asyncio
async def test_git_tool_rejects_unknown_operation(git_repo):
    tool = GitTool(str(git_repo))
    result = await tool.run(ToolRequest(name="git", arguments={"operation": "unknown_operation"}))

    assert not result.success
    assert "Unsupported Git operation" in result.error


@pytest.mark.asyncio
async def test_git_tool_handles_git_error(git_repo):
    tool = GitTool(str(git_repo))
    (git_repo / ".git").rename(git_repo / ".git_backup")

    result = await tool.run(ToolRequest(name="git", arguments={"operation": "status"}))

    assert not result.success
    assert result.error

