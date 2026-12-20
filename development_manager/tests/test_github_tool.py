import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import ApprovalDecision
from development_manager.integrations.github_tool import GitHubTool


class FakeGitHubService:
    def list_pull_requests(self, state="open"):
        return [{"number": 1, "state": state}]

    def get_pull_request(self, number):
        return {"number": number}

    def create_pull_request(self, title, body, head, draft=False):
        return {
            "number": 10,
            "title": title,
            "head": head,
            "draft": draft,
        }


class FakeApprovalSystem:
    def __init__(self, decision):
        self.decision = decision
        self.reason = None

    async def request(self, reason, step_id=""):
        self.reason = reason
        return self.decision


@pytest.mark.asyncio
async def test_list_pull_requests():
    tool = GitHubTool(service=FakeGitHubService())

    result = await tool.run(
        ToolRequest(name="github", arguments={"operation": "list_pull_requests"})
    )

    assert result.success is True
    assert result.output[0]["number"] == 1


@pytest.mark.asyncio
async def test_get_pull_request():
    tool = GitHubTool(service=FakeGitHubService())

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={"operation": "get_pull_request", "number": 7},
        )
    )

    assert result.success is True
    assert result.output["number"] == 7


@pytest.mark.asyncio
async def test_create_pull_request_requires_approval():
    tool = GitHubTool(service=FakeGitHubService())

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "create_pull_request",
                "title": "Feature",
                "head": "feature/test",
            },
        )
    )

    assert result.success is False
    assert "Approval system is required" in result.error


@pytest.mark.asyncio
async def test_rejected_pull_request_creation():
    approval = FakeApprovalSystem(ApprovalDecision.REJECTED)
    tool = GitHubTool(
        service=FakeGitHubService(),
        approval_system=approval,
    )

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "create_pull_request",
                "title": "Feature",
                "head": "feature/test",
            },
        )
    )

    assert result.success is False
    assert "not approved" in result.error
    assert "Feature" in approval.reason


@pytest.mark.asyncio
async def test_approved_pull_request_creation():
    approval = FakeApprovalSystem(ApprovalDecision.GRANTED)
    tool = GitHubTool(
        service=FakeGitHubService(),
        approval_system=approval,
    )

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "create_pull_request",
                "title": "Feature",
                "body": "Description",
                "head": "feature/test",
            },
        )
    )

    assert result.success is True
    assert result.output["number"] == 10


@pytest.mark.asyncio
async def test_unsupported_operation():
    tool = GitHubTool(service=FakeGitHubService())

    result = await tool.run(
        ToolRequest(name="github", arguments={"operation": "unknown"})
    )

    assert result.success is False
    assert "Unsupported" in result.error
