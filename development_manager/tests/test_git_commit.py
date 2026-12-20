import subprocess
import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from development_manager.version_control.git_service import (
    GitService,
    GitServiceError,
)
from development_manager.version_control.git_tool import GitTool


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)

    (repo / "README.md").write_text("initial", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True)

    return repo


def test_commit_staged_changes(git_repo):
    service = GitService(git_repo)
    (git_repo / "README.md").write_text("updated", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=git_repo, check=True)

    commit_hash = service.commit("Update README")

    assert len(commit_hash) == 40
    assert service.status().endswith("main") or "master" in service.status()


def test_commit_rejects_empty_message(git_repo):
    service = GitService(git_repo)

    with pytest.raises(GitServiceError):
        service.commit(" ")


def test_commit_rejects_nothing_to_commit(git_repo):
    service = GitService(git_repo)

    with pytest.raises(GitServiceError):
        service.commit("Empty commit")


@pytest.mark.asyncio
async def test_git_tool_commit_requires_approval(git_repo):
    tool = GitTool(str(git_repo))
    result = await tool.run(ToolRequest(
        name="git",
        arguments={"operation": "commit", "message": "Test commit"},
    ))

    assert not result.success
    assert "Approval system is required" in result.error


@pytest.mark.asyncio
async def test_git_tool_commit_rejected(git_repo, monkeypatch):
    approval = ApprovalSystem()
    tool = GitTool(str(git_repo), approval_system=approval)

    (git_repo / "README.md").write_text("updated", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=git_repo, check=True)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="git",
        arguments={"operation": "commit", "message": "Test commit"},
    ))

    assert not result.success
    assert "not approved" in result.error
    assert "README.md" in tool.git.status()


@pytest.mark.asyncio
async def test_git_tool_commit_approved(git_repo, monkeypatch):
    approval = ApprovalSystem()
    tool = GitTool(str(git_repo), approval_system=approval)

    (git_repo / "README.md").write_text("updated", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=git_repo, check=True)

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    monkeypatch.setattr(approval, "request", grant_request)

    result = await tool.run(ToolRequest(
        name="git",
        arguments={"operation": "commit", "message": "Approved commit"},
    ))

    assert result.success
    assert len(result.output) == 40
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=git_repo,
        capture_output=True,
        text=True,
        check=True,
    )
 