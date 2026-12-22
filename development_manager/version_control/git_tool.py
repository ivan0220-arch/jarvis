
from __future__ import annotations

from development_manager.core.tool import Tool, ToolRequest, ToolResult
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from development_manager.version_control.git_service import (
    GitService,
    GitServiceError,
)


class GitTool(Tool):
    name = "git"

    def __init__(
        self,
        repo_path: str,
        approval_system: ApprovalSystem | None = None,
    ):
        self.git = GitService(repo_path)
        self.approval_system = approval_system

    async def _request_approval(
        self,
        request: ToolRequest,
        reason: str,
    ) -> bool:
        if self.approval_system is None:
            return False

        decision = await self.approval_system.request(
            reason=reason,
            step_id=request.context.get("step_id", ""),
        )
        return decision == ApprovalDecision.GRANTED

    async def run(self, request: ToolRequest) -> ToolResult:
        operation = request.arguments.get("operation", "status")

        try:
            if operation in (
                "create_branch",
                "checkout_branch",
                "create_worktree",
            ):
                if not await self._request_approval(
                    request,
                    f"Git {operation}: {request.arguments}",
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Git operation requires approval",
                    )

            if operation == "status":
                output = self.git.status()

            elif operation == "branch":
                output = self.git.current_branch()

            elif operation == "branches":
                output = self.git.list_branches()

            elif operation == "diff":
                staged = request.arguments.get("staged", False)

                if not isinstance(staged, bool):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="The staged argument must be a boolean",
                    )

                output = self.git.diff(staged=staged)

            elif operation == "create_branch":
                output = self.git.create_branch(
                    request.arguments.get("branch_name", "")
                )

            elif operation == "checkout_branch":
                output = self.git.checkout_branch(
                    request.arguments.get("branch_name", "")
                )

            elif operation == "delete_branch":
                if self.approval_system is None:
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Approval system is required for branch deletion",
                    )

                branch_name = request.arguments.get("branch_name", "")

                if not await self._request_approval(
                    request,
                    f"Delete Git branch: {branch_name}",
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Git branch deletion was not approved",
                    )

                output = self.git.delete_branch(branch_name)

            elif operation == "list_worktrees":
                output = self.git.list_worktrees()

            elif operation == "create_worktree":
                output = self.git.create_worktree(
                    request.arguments.get("worktree_path", ""),
                    request.arguments.get("branch_name", ""),
                )

            elif operation == "remove_worktree":
                if self.approval_system is None:
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Approval system is required for worktree removal",
                    )

                worktree_path = request.arguments.get("worktree_path", "")

                if not await self._request_approval(
                    request,
                    f"Remove Git worktree: {worktree_path}",
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Git worktree removal was not approved",
                    )

                output = self.git.remove_worktree(worktree_path)

            elif operation == "commit":
                if self.approval_system is None:
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Approval system is required for Git commit",
                    )

                message = request.arguments.get("message", "")

                if not await self._request_approval(
                    request,
                    f"Create Git commit: {message}",
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Git commit was not approved",
                    )

                output = self.git.commit(message)
                
            elif operation == "push":
                if self.approval_system is None:
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Approval system is required for Git push",
                    )

                remote = request.arguments.get("remote", "origin")
                branch_name = request.arguments.get("branch_name")
                if branch_name is None:
                    branch_name = self.git.current_branch()

                if not await self._request_approval(
                    request,
                    f"Push Git branch: {branch_name} to {remote}",
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Git push was not approved",
                    )

                output = self.git.push(
                    remote=remote,
                    branch_name=branch_name,
                )

            else:
                return ToolResult(
                    tool=self.name,
                    success=False,
                    error=f"Unsupported Git operation: {operation}",
                )

            return ToolResult(
                tool=self.name,
                success=True,
                output=output,
            )

        except GitServiceError as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=str(exc),
            )
