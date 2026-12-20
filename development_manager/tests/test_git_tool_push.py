import subprocess

import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import (
    ApprovalDecision,
)
from development_manager.version_control.git_tool import GitTool


class FakeApprovalSystem:
    def __init__(self, decision):
        self.decision = decision
        self.reason = None

    async def request(self, reason, step_id=""):
        self.reason = reason
        return self.decision


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        )

    git("init")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")

    (repo / "test.txt").write_text("test", encoding="utf-8")
    git("add", "test.txt")
    git("commit", "-m", "Initial commit")
    git("branch", "-M", "feature/test")

    remote = tmp_path / "remote.git"
    subprocess.run(
        ["git", "init", "--bare", str(remote)],
        check=True,
        capture_output=True,
        text=True,
    )
    git("remote", "add", "origin", str(remote))

    return repo


@pytest.mark.asyncio
async def test_push_requires_approval(git_repo):
    tool = GitTool(str(git_repo))

    result = await tool.run(
        ToolRequest(name="git", arguments={"operation": "push"})
    )

    assert result.success is False
    assert "Approval system is required" in result.error


@pytest.mark.asyncio
async def test_rejected_push(git_repo):
    approval = FakeApprovalSystem(ApprovalDecision.REJECTED)
    tool = GitTool(str(git_repo), approval_system=approval)

    result = await tool.run(
        ToolRequest(name="git", arguments={"operation": "push"})
    )

    assert result.success is False
    assert "not approved" in result.error
    assert "feature/test" in approval.reason


@pytest.mark.asyncio
async def test_approved_push(git_repo):
    approval = FakeApprovalSystem(ApprovalDecision.GRANTED)
    tool = GitTool(str(git_repo), approval_system=approval)

    result = await tool.run(
        ToolRequest(name="git", arguments={"operation": "push"})
    )

    assert result.success is True
    assert "Pushed feature/test" in result.output
