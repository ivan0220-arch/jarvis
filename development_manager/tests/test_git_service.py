import subprocess

import pytest

from development_manager.version_control.git_service import (
    GitService,
    GitServiceError,
)


@pytest.fixture
def git_repo(tmp_path):
    subprocess.run(
        ["git", "init", str(tmp_path)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "JARVIS Tests"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "jarvis-tests@example.com"],
        check=True,
    )

    (tmp_path / "README.md").write_text("JARVIS test\n", encoding="utf-8")

    subprocess.run(
        ["git", "-C", str(tmp_path), "add", "README.md"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "Initial commit"],
        check=True,
        capture_output=True,
    )

    return tmp_path


def test_initializes_for_git_repository(git_repo):
    service = GitService(git_repo)
    assert service.repo_path == git_repo.resolve()


def test_rejects_non_repository(tmp_path):
    with pytest.raises(GitServiceError):
        GitService(tmp_path)


def test_current_branch(git_repo):
    service = GitService(git_repo)
    assert service.current_branch() in {"main", "master"}


def test_list_branches(git_repo):
    service = GitService(git_repo)
    branches = service.list_branches()

    assert service.current_branch() in branches


def test_status_detects_untracked_file(git_repo):
    service = GitService(git_repo)
    (git_repo / "new_file.txt").write_text("test", encoding="utf-8")

    assert "new_file.txt" in service.status()


def test_diff_detects_modified_file(git_repo):
    service = GitService(git_repo)
    (git_repo / "README.md").write_text("modified\n", encoding="utf-8")

    assert "modified" in service.diff()


def test_staged_diff(git_repo):
    service = GitService(git_repo)
    (git_repo / "README.md").write_text("staged change\n", encoding="utf-8")

    subprocess.run(
        ["git", "-C", str(git_repo), "add", "README.md"],
        check=True,
    )

    assert "staged change" in service.diff(staged=True)
