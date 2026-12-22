from unittest.mock import Mock, AsyncMock

import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import ApprovalDecision
from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)
from development_manager.integrations.github_tool import GitHubTool


SHA = "a" * 40
OLD_SHA = "b" * 40


def review(login, state, sha=SHA):
    return {
        "user": {"login": login},
        "state": state,
        "commit_id": sha,
    }


@pytest.fixture
def service():
    instance = GitHubService()
    instance.get_pull_request_reviews = Mock()

    return instance


def validate(service, reviews):
    service.get_pull_request_reviews.return_value = reviews

    return service.validate_pull_request_reviews(
        12,
        expected_sha=SHA,
    )


def test_current_review_accepted(service):
    assert validate(service, [
        review("alice", "APPROVED"),
    ])


def test_stale_review_rejected(service):
    assert not validate(service, [
        review("alice", "APPROVED", OLD_SHA),
    ])


def test_missing_review_commit_rejected(service):
    assert not validate(service, [
        review("alice", "APPROVED", None),
    ])


def test_comment_does_not_remove_approval(service):
    assert validate(service, [
        review("alice", "APPROVED"),
        review("alice", "COMMENTED"),
    ])


def test_comment_does_not_clear_changes_requested(service):
    assert not validate(service, [
        review("alice", "CHANGES_REQUESTED"),
        review("alice", "COMMENTED"),
        review("bob", "APPROVED"),
    ])


def test_dismissed_review_rejected(service):
    assert not validate(service, [
        review("alice", "APPROVED"),
        review("alice", "DISMISSED"),
    ])


def test_reviewer_identity_case_insensitive(service):
    assert not validate(service, [
        review("Alice", "APPROVED"),
        review("alice", "CHANGES_REQUESTED"),
    ])


def test_unknown_review_state_rejected(service):
    assert not validate(service, [
        review("alice", "APPROVED"),
        review("bob", "UNKNOWN"),
    ])


def test_pending_review_does_not_remove_approval(service):
    assert validate(service, [
        review("alice", "APPROVED"),
        review("alice", "PENDING"),
    ])


def test_possibly_truncated_reviews_rejected(service):
    reviews = [
        review("alice", "APPROVED")
        for _ in range(100)
    ]

    assert not validate(service, reviews)


def test_merge_rejects_stale_review(service):
    service.get_pull_request = Mock(
        return_value={
            "state": "open",
            "head": {"sha": SHA},
        }
    )

    service.validate_pull_request_checks = Mock(
        return_value=True
    )

    service.get_pull_request_reviews.return_value = [
        review("alice", "APPROVED", OLD_SHA)
    ]

    service._request = Mock(
        return_value={"merged": True}
    )

    with pytest.raises(GitHubServiceError):
        service.merge_pull_request(12)

    service._request.assert_not_called()


async def test_tool_checks_reviews_for_exact_sha(service):
    service.get_pull_request = Mock(
        return_value={
            "state": "open",
            "head": {"sha": SHA},
        }
    )

    service.validate_pull_request_checks = Mock(
        return_value=True
    )

    service.validate_pull_request_reviews = Mock(
        return_value=True
    )

    approval = Mock()

    approval.request = AsyncMock(
        return_value=ApprovalDecision.REJECTED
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

    assert result.success is False

    service.validate_pull_request_reviews.assert_called_once_with(
        12,
        expected_sha=SHA,
    )
