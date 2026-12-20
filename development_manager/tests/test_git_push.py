import subprocess

import pytest

from development_manager.version_control.git_service import (
    GitService,
    GitServiceError,
)


def run_git(path, *args):
    return subprocess.run(
        ["git", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    run_git(repo, "init")
    run_git(repo, "config", "user.name", "Test")
    run_git(repo, "config", "user.email", "test@example.com")

    (repo / "test.txt").write_text("test", encoding="utf-8")
    run_git(repo, "add", "test.txt")
    run_git(repo, "commit", "-m", "Initial commit")

    run_git(repo, "branch", "-M", "feature/test")

    remote = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--bare", str(remote))
    run_git(repo, "remote", "add", "origin", str(remote))

    return repo, remote


def test_push_feature_branch(git_repo):
    repo, remote = git_repo
    service = GitService(repo)

    result = service.push()

    assert result == "Pushed feature/test to origin"

    branches = subprocess.run(
        ["git", "branch", "--list"],
        cwd=remote,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert "feature/test" in branches


def test_push_main_is_prohibited(git_repo):
    repo, _ = git_repo
    service = GitService(repo)

    run_git(repo, "branch", "-M", "main")

    with pytest.raises(GitServiceError, match="prohibited"):
        service.push()


def test_push_wrong_branch_is_prohibited(git_repo):
    repo, _ = git_repo
    service = GitService(repo)

    with pytest.raises(GitServiceError, match="currently checked out"):
        service.push(branch_name="another-branch")
