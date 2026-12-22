import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from development_manager.version_control.git_service import (
    GitService,
    GitServiceError,
)


@pytest.fixture
def service(tmp_path):
    git = object.__new__(GitService)
    git.repo_path = tmp_path
    git.timeout = 30

    git.current_branch = Mock(return_value="feature/test")
    git.list_branches = Mock(return_value=[])
    git.list_worktrees = Mock(return_value=[])

    def fake_run(*args):
        if args == ("remote",):
            return "origin"

        if args[:2] == ("check-ref-format", "--branch"):
            return args[2]

        return ""

    git._run = Mock(side_effect=fake_run)
    return git


def assert_no_mutation(service):
    for call in service._run.call_args_list:
        args = call.args

        assert args[0] != "push"

        assert args[:2] not in (
            ("worktree", "add"),
            ("worktree", "remove"),
        )


@pytest.mark.parametrize(
    "remote",
    [
        "--all",
        "unknown",
        "https://example.invalid/repo.git",
        "",
        123,
    ],
)
def test_invalid_remote(service, remote):
    with pytest.raises(GitServiceError):
        service.push(remote=remote)

    assert_no_mutation(service)


@pytest.mark.parametrize("branch", ["main", "master"])
def test_protected_branch(service, branch):
    service.current_branch.return_value = branch

    with pytest.raises(GitServiceError):
        service.push()

    assert_no_mutation(service)


@pytest.mark.parametrize("branch", ["", False, 0])
def test_invalid_explicit_push_branch(service, branch):
    with pytest.raises(GitServiceError):
        service.push(branch_name=branch)

    assert_no_mutation(service)


def test_configured_remote_allowed(service):
    result = service.push(remote="origin")

    assert result == "Pushed feature/test to origin"


def test_git_error_masks_secret(tmp_path, monkeypatch):
    git = object.__new__(GitService)
    git.repo_path = tmp_path
    git.timeout = 30

    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"

    monkeypatch.setattr(
        subprocess,
        "run",
        Mock(
            return_value=subprocess.CompletedProcess(
                args=["git"],
                returncode=1,
                stdout="",
                stderr=f"Authentication failed: {secret}",
            )
        ),
    )

    with pytest.raises(GitServiceError) as error:
        git._run("status")

    assert secret not in str(error.value)


def test_create_worktree_rejects_sandbox_root(service):
    root = service.repo_path / ".worktrees"

    with pytest.raises(GitServiceError):
        service.create_worktree(root, "agent/test")

    assert_no_mutation(service)


def test_remove_worktree_rejects_sandbox_root(service):
    root = service.repo_path / ".worktrees"
    root.mkdir()

    service.list_worktrees.return_value = [
        {"worktree": str(root)}
    ]

    with pytest.raises(GitServiceError):
        service.remove_worktree(root)

    assert_no_mutation(service)


@pytest.mark.parametrize("operation", ["create", "remove"])
def test_worktree_redirected_sandbox(
    service, monkeypatch, operation
):
    root = service.repo_path / ".worktrees"
    outside = service.repo_path / "external"
    outside.mkdir()

    target = root / "agent"
    original_resolve = Path.resolve

    def fake_resolve(path, *args, **kwargs):
        if path == root:
            return outside

        if path == target:
            return outside / "agent"

        return original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", fake_resolve)

    service.list_worktrees.return_value = [
        {"worktree": str(outside / "agent")}
    ]

    with pytest.raises(GitServiceError):
        if operation == "create":
            service.create_worktree(
                target,
                "agent/test",
            )
        else:
            service.remove_worktree(target)

    assert_no_mutation(service)
