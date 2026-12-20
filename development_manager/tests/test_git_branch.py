from pathlib import Path
import re
import subprocess

from development_manager.version_control.git_service import GitService, GitServiceError


def test_create_branch(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=tmp_path, check=True, capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=tmp_path, check=True, capture_output=True,
    )
    (tmp_path / "README.md").write_text("test", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=tmp_path, check=True, capture_output=True,
    )

    service = GitService(tmp_path)
    service.create_branch("agent/test-task")

    assert "agent/test-task" in service.list_branches()
    assert service.current_branch() == "master" or service.current_branch() == "main"


def test_create_branch_rejects_invalid_name(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    service = GitService(tmp_path)

    try:
        service.create_branch("../unsafe")
    except GitServiceError:
        pass
    else:
        raise AssertionError("Invalid branch name must be rejected")
