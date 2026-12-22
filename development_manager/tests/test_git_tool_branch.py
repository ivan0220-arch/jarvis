import subprocess
import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import ApprovalSystem
from development_manager.version_control.git_tool import GitTool


@pytest.fixture
def git_repo(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    (tmp_path / "README.md").write_text("test", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=tmp_path, check=True)
    return tmp_path


@pytest.fixture
def approved_tool(git_repo, monkeypatch):
    monkeypatch.setenv("DM_AUTO_APPROVE", "1")
    approval = ApprovalSystem()
    return GitTool(str(git_repo), approval_system=approval)


@pytest.mark.asyncio
async def test_git_tool_create_branch(git_repo, approval_auto):
    tool = GitTool(str(git_repo), approval_system=approval_auto)
    result = await tool.run(ToolRequest(name="git", arguments={
        "operation": "create_branch",
        "branch_name": "agent/task-1",
    }))
    assert result.success is True
    assert "agent/task-1" in tool.git.list_branches()


@pytest.mark.asyncio
async def test_git_tool_create_branch_rejects_invalid_name(git_repo, approval_auto):
    tool = GitTool(str(git_repo), approval_system=approval_auto)
    result = await tool.run(ToolRequest(name="git", arguments={
        "operation": "create_branch",
        "branch_name": "../unsafe",
    }))
    assert result.success is False


@pytest.mark.asyncio
async def test_checkout_branch(git_repo, approval_auto):
    tool = GitTool(str(git_repo), approval_system=approval_auto)
    tool.git.create_branch("agent/checkout-test")

    result = await tool.run(ToolRequest(name="git", arguments={
        "operation": "checkout_branch",
        "branch_name": "agent/checkout-test",
    }))

    assert result.success is True
    assert result.output == "agent/checkout-test"


@pytest.mark.asyncio
async def test_checkout_missing_branch(git_repo, approval_auto):
    tool = GitTool(str(git_repo), approval_system=approval_auto)
    result = await tool.run(ToolRequest(name="git", arguments={
        "operation": "checkout_branch",
        "branch_name": "missing-branch",
    }))
    assert result.success is False


@pytest.mark.asyncio
async def test_delete_branch(approved_tool):
    approved_tool.git.create_branch("agent/delete-test")

    result = await approved_tool.run(ToolRequest(name="git", arguments={
        "operation": "delete_branch",
        "branch_name": "agent/delete-test",
    }))

    assert result.success is True
    assert "agent/delete-test" not in approved_tool.git.list_branches()


@pytest.mark.asyncio
async def test_delete_current_branch_rejected(approved_tool):
    result = await approved_tool.run(ToolRequest(name="git", arguments={
        "operation": "delete_branch",
        "branch_name": approved_tool.git.current_branch(),
    }))

    assert result.success is False


@pytest.mark.asyncio
async def test_delete_branch_without_approval_system(git_repo):
    tool = GitTool(str(git_repo))
    tool.git.create_branch("agent/no-approval")

    result = await tool.run(ToolRequest(name="git", arguments={
        "operation": "delete_branch",
        "branch_name": "agent/no-approval",
    }))

    assert result.success is False
    assert "agent/no-approval" in tool.git.list_branches()

@pytest.mark.asyncio
async def test_delete_branch_rejected_by_approval(git_repo, monkeypatch):
    from development_manager.security.approval_system import ApprovalDecision

    class RejectApproval:
        async def request(self, **kwargs):
            return ApprovalDecision.REJECTED

    tool = GitTool(str(git_repo), approval_system=RejectApproval())
    tool.git.create_branch("agent/rejected-delete")

    result = await tool.run(ToolRequest(name="git", arguments={
        "operation": "delete_branch",
        "branch_name": "agent/rejected-delete",
    }))

    assert result.success is False
    assert "agent/rejected-delete" in tool.git.list_branches()
