import pytest

from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)


class FakeGitHubService(GitHubService):
    def __init__(self, response):
        super().__init__()
        self.response = response
        self.requested_endpoint = None

    def _request(self, method, endpoint, **kwargs):
        self.requested_endpoint = endpoint
        return self.response


def test_get_pull_request_files():
    files = [
        {"filename": "main.py", "status": "modified"},
        {"filename": "tests/test_main.py", "status": "added"},
    ]
    service = FakeGitHubService(files)

    result = service.get_pull_request_files(12)

    assert result == files
    assert service.requested_endpoint == "pulls/12/files?per_page=100"


def test_get_pull_request_files_rejects_invalid_number():
    service = FakeGitHubService([])

    with pytest.raises(GitHubServiceError, match="Invalid"):
        service.get_pull_request_files(0)


def test_get_pull_request_files_rejects_invalid_response():
    service = FakeGitHubService({"message": "unexpected"})

    with pytest.raises(GitHubServiceError, match="Unexpected"):
        service.get_pull_request_files(12)
