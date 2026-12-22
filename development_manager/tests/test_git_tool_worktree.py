import subprocess
import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from development_manager.version_control.git_tool import GitTool


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)

    (repo / "README.md").write_text("test", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True)

    return repo


@pytest.mark.asyncio
async def test_list_worktrees(git_repo):
    tool = GitTool(str(git_repo))

    result = await tool.run(ToolRequest(
        name="git",
        arguments={"operation": "list_worktrees"},
    ))

    assert result.success
    assert len(result.output) == 1


@pytest.mark.asyncio
async def test_create_worktree(git_repo, approval_auto):
    tool = GitTool(str(git_repo), approval_system=approval_auto)
    target = git_repo / ".worktrees" / "agent-test"

    result = await tool.run(ToolRequest(
        name="git",
        arguments={
            "operation": "create_worktree",
            "worktree_path": str(target),
            "branch_name": "agent/test",
        },
    ))

    assert result.success
    assert target.is_dir()


@pytest.mark.asyncio
async def test_remove_worktree_requires_approval_system(git_repo):
    tool = GitTool(str(git_repo))
    target = git_repo / ".worktrees" / "agent-test"
    tool.git.create_worktree(target, "agent/test")

    result = await tool.run(ToolRequest(
        name="git",
        arguments={
            "operation": "remove_worktree",
            "worktree_path": str(target),
        },
    ))

    assert not result.success
    assert "Approval system is required" in result.error
    assert target.is_dir()


@pytest.mark.asyncio
async def test_remove_worktree_rejected(git_repo, monkeypatch):
    monkeypatch.delenv("DM_AUTO_APPROVE", raising=False)
    approval = ApprovalSystem()
    tool = GitTool(str(git_repo), approval_system=approval)

    target = git_repo / ".worktrees" / "agent-test"
    tool.git.create_worktree(target, "agent/test")

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="git",
        arguments={
            "operation": "remove_worktree",
            "worktree_path": str(target),
        },
    ))

    assert not result.success
    assert "not approved" in result.error
    assert target.is_dir()


@pytest.mark.asyncio
async def test_remove_worktree_approved(git_repo, monkeypatch):
    approval = ApprovalSystem()
    tool = GitTool(str(git_repo), approval_system=approval)

    target = git_repo / ".worktrees" / "agent-test"
    tool.git.create_worktree(target, "agent/test")

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    monkeypatch.setattr(approval, "request", grant_request)

    result = await tool.run(ToolRequest(
        name="git",
        arguments={
            "operation": "remove_worktree",
            "worktree_path": str(target),
        },
    ))

    assert result.success
    assert not target.exists()
