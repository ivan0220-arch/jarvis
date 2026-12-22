import pytest

from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)


class FakeGitHubService(GitHubService):
    def __init__(self, pull_request, checks):
        super().__init__()
        self.pull_request = pull_request
        self.checks = checks
        self.requested_endpoint = None

    def get_pull_request(self, number):
        return self.pull_request

    def _request(self, method, endpoint, **kwargs):
        self.requested_endpoint = endpoint
        return self.checks


def test_get_pull_request_checks():
    service = FakeGitHubService(
        {"head": {"sha": "abc1230000000000000000000000000000000000"}},
        {"total_count": 1, "check_runs": [{"name": "CI", "conclusion": "success"}]},
    )

    result = service.get_pull_request_checks(12)

    assert result["total_count"] == 1
    assert service.requested_endpoint == (
        "commits/abc1230000000000000000000000000000000000/check-runs?per_page=100"
    )


def test_get_pull_request_checks_missing_sha():
    service = FakeGitHubService(
        {"head": {}},
        {},
    )

    with pytest.raises(GitHubServiceError, match="SHA"):
        service.get_pull_request_checks(12)


def test_get_pull_request_checks_invalid_response():
    service = FakeGitHubService(
        {"head": {"sha": "abc1230000000000000000000000000000000000"}},
        [],
    )

    with pytest.raises(GitHubServiceError, match="Unexpected"):
        service.get_pull_request_checks(12)
