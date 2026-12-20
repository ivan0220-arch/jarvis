import pytest

from development_manager.core.tool import ToolRequest
from development_manager.integrations.github_tool import GitHubTool


class FakeGitHubService:
    def get_pull_request_diff(self, number):
        return f"diff for PR #{number}"


@pytest.mark.asyncio
async def test_get_pull_request_diff():
    tool = GitHubTool(service=FakeGitHubService())

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "get_pull_request_diff",
                "number": 12,
            },
        )
    )

    assert result.success is True
    assert result.output == "diff for PR #12"


@pytest.mark.asyncio
async def test_get_pull_request_diff_without_number():
    tool = GitHubTool(service=FakeGitHubService())

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "get_pull_request_diff",
            },
        )
    )

    assert result.success is False
    assert "Invalid" in result.error
