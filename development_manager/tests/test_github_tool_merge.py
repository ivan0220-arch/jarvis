import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import ApprovalDecision
from development_manager.integrations.github_tool import GitHubTool


class FakeGitHubService:
    def __init__(self, checks_passed=True, reviews_passed=True):
        self.merge_called = False
        self.merge_number = None
        self.merge_method = None
        self.checks_passed = checks_passed
        self.reviews_passed = reviews_passed

    def get_pull_request(self, number):
        return {
            "state": "open",
            "head": {"sha": "a" * 40},
        }

    def validate_pull_request_checks(self, number, *, expected_sha=None):
        return self.checks_passed

    def validate_pull_request_reviews(self, number, *, expected_sha=None):
        return self.reviews_passed

    def merge_pull_request(self, number, merge_method="squash", *, expected_sha=None):
        self.merge_called = True
        self.merge_number = number
        self.merge_method = merge_method
        self.merge_sha = expected_sha
        return {
            "merged": True,
            "message": f"PR #{number} merged",
        }


class FakeApprovalSystem:
    def __init__(self, decision):
        self.decision = decision
        self.request_called = False

    async def request(self, reason, step_id=""):
        self.request_called = True
        return self.decision


@pytest.mark.asyncio
async def test_merge_requires_approval():
    service = FakeGitHubService()
    tool = GitHubTool(service=service, approval_system=None)

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={"operation": "merge_pull_request", "number": 12},
        )
    )

    assert result.success is False
    assert "Approval" in result.error
    assert service.merge_called is False


@pytest.mark.asyncio
async def test_merge_rejected_by_approval():
    service = FakeGitHubService()
    approval = FakeApprovalSystem(ApprovalDecision.REJECTED)
    tool = GitHubTool(service=service, approval_system=approval)

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={"operation": "merge_pull_request", "number": 12},
        )
    )

    assert result.success is False
    assert "not approved" in result.error
    assert approval.request_called is True
    assert service.merge_called is False


@pytest.mark.asyncio
async def test_merge_granted_by_approval():
    service = FakeGitHubService()
    approval = FakeApprovalSystem(ApprovalDecision.GRANTED)
    tool = GitHubTool(service=service, approval_system=approval)

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "merge_pull_request",
                "number": 12,
                "merge_method": "squash",
            },
        )
    )

    assert result.success is True
    assert result.output["merged"] is True
    assert service.merge_called is True
    assert service.merge_number == 12
    assert service.merge_method == "squash"
    assert service.merge_sha == "a" * 40


@pytest.mark.asyncio
async def test_merge_blocked_when_ci_fails():
    service = FakeGitHubService(checks_passed=False)
    approval = FakeApprovalSystem(ApprovalDecision.GRANTED)
    tool = GitHubTool(service=service, approval_system=approval)

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={"operation": "merge_pull_request", "number": 12},
        )
    )

    assert result.success is False
    assert "CI checks" in result.error
    assert approval.request_called is False
    assert service.merge_called is False


@pytest.mark.asyncio
async def test_merge_blocked_when_review_missing():
    service = FakeGitHubService(reviews_passed=False)
    approval = FakeApprovalSystem(ApprovalDecision.GRANTED)
    tool = GitHubTool(service=service, approval_system=approval)

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={"operation": "merge_pull_request", "number": 12},
        )
    )

    assert result.success is False
    assert "required approval review" in result.error
    assert approval.request_called is False
    assert service.merge_called is False
