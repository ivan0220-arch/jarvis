from unittest.mock import AsyncMock, Mock

import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import ApprovalDecision
from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)
from development_manager.integrations.github_tool import GitHubTool


OLD_SHA = "a" * 40
NEW_SHA = "b" * 40


@pytest.fixture
def service():
    instance = GitHubService()

    instance.get_pull_request = Mock(
        return_value={
            "state": "open",
            "head": {"sha": OLD_SHA},
            "base": {"ref": "main"},
        }
    )

    instance.validate_pull_request_checks = Mock(
        return_value=True
    )

    instance.validate_pull_request_reviews = Mock(
        return_value=True
    )

    instance._request = Mock(
        return_value={"merged": True}
    )

    return instance


@pytest.mark.parametrize(
    "head",
    [None, {}, {"sha": "short"}],
)
def test_merge_requires_valid_sha(service, head):
    service.get_pull_request.return_value["head"] = head

    with pytest.raises(GitHubServiceError):
        service.merge_pull_request(12)

    service._request.assert_not_called()


def test_merge_sends_exact_sha(service):
    service.merge_pull_request(12)

    service._request.assert_called_once_with(
        "PUT",
        "pulls/12/merge",
        json={
            "merge_method": "squash",
            "sha": OLD_SHA,
        },
    )


def test_merge_rejects_changed_sha(service):
    service.get_pull_request.return_value["head"]["sha"] = NEW_SHA

    with pytest.raises(GitHubServiceError):
        service.merge_pull_request(
            12,
            expected_sha=OLD_SHA,
        )

    service._request.assert_not_called()


def test_merge_validates_checks_for_exact_sha(service):
    service.merge_pull_request(12)

    service.validate_pull_request_checks.assert_called_once_with(
        12,
        expected_sha=OLD_SHA,
    )


def test_checks_reject_changed_head():
    service = GitHubService()
    service.get_pull_request = Mock(
        return_value={"head": {"sha": NEW_SHA}}
    )
    service._request = Mock()

    with pytest.raises(GitHubServiceError):
        service.get_pull_request_checks(
            12,
            expected_sha=OLD_SHA,
        )

    service._request.assert_not_called()


def test_check_validation_forwards_sha():
    service = GitHubService()

    service.get_pull_request_checks = Mock(
        return_value={
            "total_count": 1,
            "check_runs": [
                {
                    "status": "completed",
                    "conclusion": "success",
                }
            ],
        }
    )

    assert service.validate_pull_request_checks(
        12,
        expected_sha=OLD_SHA,
    )

    service.get_pull_request_checks.assert_called_once_with(
        12,
        expected_sha=OLD_SHA,
    )


async def test_tool_binds_approved_sha(service):
    approval = Mock()

    approval.request = AsyncMock(
        return_value=ApprovalDecision.GRANTED
    )

    service.merge_pull_request = Mock(
        return_value={"merged": True}
    )

    tool = GitHubTool(
        service=service,
        approval_system=approval,
    )

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "merge_pull_request",
                "number": 12,
            },
        )
    )

    assert result.success is True

    service.merge_pull_request.assert_called_once_with(
        number=12,
        merge_method="squash",
        expected_sha=OLD_SHA,
    )

    assert OLD_SHA in approval.request.call_args.kwargs["reason"]


async def test_tool_rejects_sha_changed_during_approval(service):
    approval = Mock()

    async def approve(**kwargs):
        service.get_pull_request.return_value["head"]["sha"] = NEW_SHA
        return ApprovalDecision.GRANTED

    approval.request = AsyncMock(side_effect=approve)

    tool = GitHubTool(
        service=service,
        approval_system=approval,
    )

    result = await tool.run(
        ToolRequest(
            name="github",
            arguments={
                "operation": "merge_pull_request",
                "number": 12,
            },
        )
    )

    assert result.success is False
    service._request.assert_not_called()
