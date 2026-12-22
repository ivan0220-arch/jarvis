from __future__ import annotations

import subprocess
from pathlib import Path

from development_manager.core.secret_masker import mask_secrets


class GitServiceError(RuntimeError):
    """Ошибка выполнения Git-операции."""


class GitService:
    def __init__(
        self,
        repo_path: str | Path,
        timeout: int = 30,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.timeout = timeout

        if not self.repo_path.is_dir():
            raise GitServiceError("Project directory does not exist")

        result = self._run("rev-parse", "--show-toplevel")
        git_root = Path(result).resolve()

        if git_root != self.repo_path:
            raise GitServiceError(
                "The specified directory is not the Git repository root"
            )

    def _run(self, *args: str) -> str:
        try:
            result = subprocess.run(
                ["git", *args],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitServiceError("Git operation timed out") from exc
        except FileNotFoundError as exc:
            raise GitServiceError("Git executable not found") from exc

        if result.returncode != 0:
            message = result.stderr.strip() or "Git operation failed"
            raise GitServiceError(mask_secrets(message))

        return result.stdout.strip()

    def status(self) -> str:
        return self._run("status", "--short", "--branch")

    def current_branch(self) -> str:
        return self._run("branch", "--show-current")

    def list_branches(self) -> list[str]:
        output = self._run(
            "for-each-ref",
            "--format=%(refname:short)",
            "refs/heads",
        )
        return output.splitlines() if output else []

    def diff(self, staged: bool = False) -> str:
        if staged:
            return self._run("diff", "--cached", "--no-ext-diff")
        return self._run("diff", "--no-ext-diff")

    def create_branch(self, branch_name: str) -> str:
        if not isinstance(branch_name, str) or not branch_name.strip():
            raise GitServiceError("Branch name must not be empty")

        self._run("check-ref-format", "--branch", branch_name)
        self._run("branch", branch_name)

        return branch_name

    def checkout_branch(self, branch_name: str) -> str:
        if not isinstance(branch_name, str) or not branch_name.strip():
            raise GitServiceError("Branch name must not be empty")

        self._run("check-ref-format", "--branch", branch_name)

        branches = self.list_branches()
        if branch_name not in branches:
            raise GitServiceError("Local branch does not exist")

        self._run("switch", "--", branch_name)
        return self.current_branch()

    def delete_branch(self, branch_name: str) -> str:
        if not isinstance(branch_name, str) or not branch_name.strip():
            raise GitServiceError("Branch name must not be empty")

        self._run("check-ref-format", "--branch", branch_name)

        if branch_name == self.current_branch():
            raise GitServiceError("Cannot delete the currently checked out branch")

        if branch_name not in self.list_branches():
            raise GitServiceError("Local branch does not exist")

        self._run("branch", "-d", "--", branch_name)
        return branch_name

    def list_worktrees(self) -> list[dict[str, str]]:
        output = self._run("worktree", "list", "--porcelain")
        worktrees = []
        current: dict[str, str] = {}

        for line in output.splitlines():
            if not line:
                if current:
                    worktrees.append(current)
                    current = {}
                continue

            key, _, value = line.partition(" ")
            current[key] = value

        if current:
            worktrees.append(current)

        return worktrees

    def _resolve_worktree_path(
        self,
        worktree_path: str | Path,
    ) -> Path:
        if not isinstance(worktree_path, (str, Path)):
            raise GitServiceError("Invalid worktree path")

        if not str(worktree_path).strip():
            raise GitServiceError("Worktree path must not be empty")

        allowed_root = self.repo_path / ".worktrees"

        try:
            if (
                allowed_root.is_symlink()
                or allowed_root.resolve() != allowed_root
            ):
                raise GitServiceError("Unsafe worktree sandbox")

            candidate = Path(worktree_path)

            if not candidate.is_absolute():
                if candidate.drive or candidate.root:
                    raise GitServiceError("Ambiguous worktree path")

                candidate = self.repo_path / candidate

            target = candidate.resolve()

        except (ValueError, OSError, RuntimeError) as exc:
            if isinstance(exc, GitServiceError):
                raise

            raise GitServiceError("Invalid worktree path") from exc

        if (
            target == self.repo_path
            or target == allowed_root
            or target != candidate
            or not target.is_relative_to(allowed_root)
        ):
            raise GitServiceError(
                "Worktree path must be inside .worktrees"
            )

        return target

    def create_worktree(
        self,
        worktree_path: str | Path,
        branch_name: str,
    ) -> str:
        if not isinstance(branch_name, str) or not branch_name.strip():
            raise GitServiceError("Branch name must not be empty")

        self._run("check-ref-format", "--branch", branch_name)

        target = self._resolve_worktree_path(worktree_path)

        if target.exists():
            raise GitServiceError("Worktree directory already exists")

        if branch_name in self.list_branches():
            raise GitServiceError("Branch already exists")

        target.parent.mkdir(parents=True, exist_ok=True)
        self._resolve_worktree_path(target)

        self._run(
            "worktree",
            "add",
            "-b",
            branch_name,
            str(target),
        )

        return str(target)
    def remove_worktree(self, worktree_path: str | Path) -> str:
        target = self._resolve_worktree_path(worktree_path)

        worktrees = self.list_worktrees()
        registered_paths = {
            Path(item["worktree"]).resolve()
            for item in worktrees
        }

        if target not in registered_paths:
            raise GitServiceError("Worktree is not registered")

        self._run("worktree", "remove", str(target))

        return str(target) 
    def commit(self, message: str) -> str:
        if not isinstance(message, str) or not message.strip():
            raise GitServiceError("Commit message must not be empty")

        status = self._run("status", "--porcelain")
        if not status:
            raise GitServiceError("Nothing to commit")

        self._run("commit", "-m", message.strip())

        return self._run("rev-parse", "HEAD")
    def push(
        self,
        remote: str = "origin",
        branch_name: str | None = None,
    ) -> str:
        if (
            not isinstance(remote, str)
            or not remote.strip()
            or remote != remote.strip()
            or remote.startswith("-")
        ):
            raise GitServiceError("Invalid remote name")

        remotes = self._run("remote").splitlines()

        if remote not in remotes:
            raise GitServiceError("Remote is not configured")

        branch = (
            self.current_branch()
            if branch_name is None
            else branch_name
        )

        if not isinstance(branch, str) or not branch.strip():
            raise GitServiceError("Branch name must not be empty")

        validated_branch = self._run(
            "check-ref-format",
            "--branch",
            branch,
        )

        if validated_branch != branch:
            raise GitServiceError("Invalid branch name")

        if branch.casefold() in {"main", "master"}:
            raise GitServiceError(
                f"Direct push to {branch} is prohibited"
            )

        if branch != self.current_branch():
            raise GitServiceError(
                "Push branch must match the currently checked out branch"
            )

        ref = f"refs/heads/{branch}"

        self._run(
            "push",
            "--set-upstream",
            "--",
            remote,
            f"{ref}:{ref}",
        )

        return f"Pushed {branch} to {remote}"
