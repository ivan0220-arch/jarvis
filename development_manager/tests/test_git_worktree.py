import subprocess
from pathlib import Path
import pytest

from development_manager.version_control.git_service import GitService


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


def test_list_worktrees_contains_main_repository(git_repo):
    service = GitService(git_repo)

    worktrees = service.list_worktrees()

    assert len(worktrees) == 1
    assert Path(worktrees[0]["worktree"]).resolve() == git_repo.resolve()


def test_list_worktrees_contains_branch(git_repo):
    service = GitService(git_repo)

    worktrees = service.list_worktrees()

    assert "branch" in worktrees[0]
    assert worktrees[0]["branch"].startswith("refs/heads/")


def test_create_worktree(git_repo):
    service = GitService(git_repo)
    target = git_repo / ".worktrees" / "agent-1"

    result = service.create_worktree(target, "agent/task-1")

    assert Path(result).resolve() == target.resolve()
    assert target.is_dir()

    worktrees = service.list_worktrees()
    assert any(
        Path(item["worktree"]).resolve() == target.resolve()
        for item in worktrees
    )


def test_create_worktree_rejects_path_outside_repository(git_repo):
    service = GitService(git_repo)
    target = git_repo.parent / "outside-worktree"

    with pytest.raises(Exception):
        service.create_worktree(target, "agent/outside")


def test_create_worktree_rejects_existing_branch(git_repo):
    service = GitService(git_repo)
    service.create_branch("agent/existing")

    target = git_repo / ".worktrees" / "existing"

    with pytest.raises(Exception):
        service.create_worktree(target, "agent/existing")

def test_create_worktree_rejects_existing_directory(git_repo):
    service = GitService(git_repo)
    target = git_repo / ".worktrees" / "existing-dir"
    target.mkdir(parents=True)

    with pytest.raises(Exception):
        service.create_worktree(target, "agent/new-branch")

def test_remove_worktree(git_repo):
    service = GitService(git_repo)
    target = git_repo / ".worktrees" / "agent-remove"

    service.create_worktree(target, "agent/remove-test")
    result = service.remove_worktree(target)

    assert Path(result).resolve() == target.resolve()
    assert not target.exists()


def test_remove_worktree_rejects_main_repository(git_repo):
    service = GitService(git_repo)

    with pytest.raises(Exception):
        service.remove_worktree(git_repo)


def test_remove_worktree_rejects_external_path(git_repo):
    service = GitService(git_repo)
    target = git_repo.parent / "outside-worktree"

    with pytest.raises(Exception):
        service.remove_worktree(target)
