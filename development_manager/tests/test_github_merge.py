import pytest

from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)


class FakeGitHubService(GitHubService):
    def __init__(
        self,
        pull_request,
        response,
        checks_passed=True,
        reviews=None,
    ):
        super().__init__()
        self.pull_request = pull_request
        self.response = response
        self.checks_passed = checks_passed
        self.reviews = reviews if reviews is not None else [
            {"user": {"login": "reviewer"}, "state": "APPROVED", "commit_id": "a" * 40}
        ]
        self.requested_endpoint = None
        self.requested_json = None

    def get_pull_request(self, number):
        return self.pull_request

    def validate_pull_request_checks(self, number, *, expected_sha=None):
        return self.checks_passed

    def get_pull_request_reviews(self, number):
        return self.reviews

    def _request(self, method, endpoint, **kwargs):
        self.requested_endpoint = endpoint
        self.requested_json = kwargs.get("json")
        return self.response


def test_merge_pull_request():
    service = FakeGitHubService(
        {"state": "open", "head": {"sha": "a" * 40}},
        {"merged": True, "message": "Pull Request successfully merged"},
    )

    result = service.merge_pull_request(12)

    assert result["merged"] is True
    assert service.requested_endpoint == "pulls/12/merge"
    assert service.requested_json == {"merge_method": "squash", "sha": "a" * 40}


def test_merge_rejects_closed_pr():
    service = FakeGitHubService(
        {"state": "closed"},
        {"merged": False},
    )

    with pytest.raises(GitHubServiceError, match="not open"):
        service.merge_pull_request(12)


def test_merge_rejects_invalid_method():
    service = FakeGitHubService(
        {"state": "open", "head": {"sha": "a" * 40}},
        {"merged": True},
    )

    with pytest.raises(GitHubServiceError, match="Invalid"):
        service.merge_pull_request(12, "invalid")


def test_merge_rejects_invalid_response():
    service = FakeGitHubService(
        {"state": "open", "head": {"sha": "a" * 40}},
        {"merged": False, "message": "Merge conflict"},
    )

    with pytest.raises(GitHubServiceError, match="Merge conflict"):
        service.merge_pull_request(12)


def test_merge_rejects_failed_ci():
    service = FakeGitHubService(
        {"state": "open", "head": {"sha": "a" * 40}},
        {"merged": True},
        checks_passed=False,
    )

    with pytest.raises(GitHubServiceError, match="CI checks"):
        service.merge_pull_request(12)

    assert service.requested_endpoint is None


def test_merge_rejects_missing_approval():
    service = FakeGitHubService(
        {"state": "open", "head": {"sha": "a" * 40}},
        {"merged": True},
        reviews=[
            {"user": {"login": "reviewer"}, "state": "COMMENTED"}
        ],
    )

    with pytest.raises(GitHubServiceError, match="required approval"):
        service.merge_pull_request(12)

    assert service.requested_endpoint is None


def test_merge_rejects_changes_requested():
    service = FakeGitHubService(
        {"state": "open", "head": {"sha": "a" * 40}},
        {"merged": True},
        reviews=[
            {"user": {"login": "reviewer"}, "state": "APPROVED", "commit_id": "a" * 40},
            {"user": {"login": "reviewer2"}, "state": "CHANGES_REQUESTED"},
        ],
    )

    with pytest.raises(GitHubServiceError, match="required approval"):
        service.merge_pull_request(12)

    assert service.requested_endpoint is None
