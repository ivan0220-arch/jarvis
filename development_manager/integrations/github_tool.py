
from __future__ import annotations

from development_manager.core.tool import Tool, ToolRequest, ToolResult
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)


class GitHubTool(Tool):
    name = "github"

    def __init__(
        self,
        service: GitHubService | None = None,
        approval_system: ApprovalSystem | None = None,
    ) -> None:
        self.github = service or GitHubService()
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

    @staticmethod
    def _validate_pr_number(number: object) -> int:
        if (
            not isinstance(number, int)
            or isinstance(number, bool)
            or number <= 0
        ):
            raise GitHubServiceError("Invalid pull request number")
        return number

    async def run(self, request: ToolRequest) -> ToolResult:
        operation = request.arguments.get(
            "operation",
            "list_pull_requests",
        )

        try:
            if operation == "list_pull_requests":
                output = self.github.list_pull_requests(
                    state=request.arguments.get("state", "open")
                )

            elif operation == "get_pull_request":
                number = self._validate_pr_number(
                    request.arguments.get("number")
                )
                output = self.github.get_pull_request(number)

            elif operation == "get_pull_request_diff":
                number = self._validate_pr_number(
                    request.arguments.get("number")
                )
                output = self.github.get_pull_request_diff(number)

            elif operation == "get_pull_request_files":
                number = self._validate_pr_number(
                    request.arguments.get("number")
                )
                output = self.github.get_pull_request_files(number)

            elif operation == "get_pull_request_checks":
                number = self._validate_pr_number(
                    request.arguments.get("number")
                )
                output = self.github.get_pull_request_checks(number)

            elif operation == "get_pull_request_reviews":
                number = self._validate_pr_number(
                    request.arguments.get("number")
                )
                output = self.github.get_pull_request_reviews(number)

            elif operation == "merge_pull_request":
                number = self._validate_pr_number(
                    request.arguments.get("number")
                )

                if self.approval_system is None:
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Approval system is required for PR merge",
                    )

                merge_method = request.arguments.get(
                    "merge_method",
                    "squash",
                )

                if (
                    not isinstance(merge_method, str)
                    or merge_method not in {"merge", "squash", "rebase"}
                ):
                    raise GitHubServiceError("Invalid merge method")

                pull_request = self.github.get_pull_request(number)

                if pull_request.get("state") != "open":
                    raise GitHubServiceError(
                        "Pull request is not open"
                    )

                sha = GitHubService._extract_head_sha(pull_request)

                if not self.github.validate_pull_request_checks(
                    number,
                    expected_sha=sha,
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error=(
                            f"Cannot merge PR #{number}: "
                            "CI checks are missing, pending, or unsuccessful"
                        ),
                    )

                if not self.github.validate_pull_request_reviews(
                    number,
                    expected_sha=sha,
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error=(
                            f"Cannot merge PR #{number}: "
                            "required approval review is missing"
                        ),
                    )

                if not await self._request_approval(
                    request,
                    f"Merge GitHub PR #{number} using {merge_method}, SHA: {sha}",
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Pull request merge was not approved",
                    )

                output = self.github.merge_pull_request(
                    number=number,
                    merge_method=merge_method,
                    expected_sha=sha,
                )

            elif operation == "create_pull_request":
                if self.approval_system is None:
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error=(
                            "Approval system is required "
                            "for pull request creation"
                        ),
                    )

                title = request.arguments.get("title", "")
                head = request.arguments.get("head", "")

                if not await self._request_approval(
                    request,
                    f"Create GitHub PR: {title} ({head} -> main)",
                ):
                    return ToolResult(
                        tool=self.name,
                        success=False,
                        error="Pull request creation was not approved",
                    )

                output = self.github.create_pull_request(
                    title=title,
                    body=request.arguments.get("body", ""),
                    head=head,
                    draft=request.arguments.get("draft", False),
                )

            else:
                return ToolResult(
                    tool=self.name,
                    success=False,
                    error=f"Unsupported GitHub operation: {operation}",
                )

            return ToolResult(
                tool=self.name,
                success=True,
                output=output,
            )

        except GitHubServiceError as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=str(exc),
            )

