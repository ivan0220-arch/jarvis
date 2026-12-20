import httpx
import pytest

from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("JARVIS_GITHUB_TOKEN", "test-token")
    return GitHubService()


def test_get_pull_request_diff(service, monkeypatch):
    expected_diff = "diff --git a/test.py b/test.py\n+print('test')"

    def mock_get(url, **kwargs):
        assert url.endswith("/repos/ivan0220-arch/jarvis/pulls/12")
        assert kwargs["headers"]["Accept"] == "application/vnd.github.diff"

        return httpx.Response(200, text=expected_diff)

    monkeypatch.setattr(httpx, "get", mock_get)

    result = service.get_pull_request_diff(12)

    assert result == expected_diff


def test_diff_requires_token(monkeypatch):
    monkeypatch.delenv("JARVIS_GITHUB_TOKEN", raising=False)

    with pytest.raises(GitHubServiceError, match="token"):
        GitHubService().get_pull_request_diff(12)


def test_diff_rejects_invalid_number(service):
    with pytest.raises(GitHubServiceError, match="Invalid"):
        service.get_pull_request_diff(0)


def test_diff_handles_api_error(service, monkeypatch):
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *args, **kwargs: httpx.Response(404),
    )

    with pytest.raises(GitHubServiceError, match="404"):
        service.get_pull_request_diff(12)


def test_diff_handles_timeout(service, monkeypatch):
    def mock_get(*args, **kwargs):
        raise httpx.TimeoutException("timeout")

    monkeypatch.setattr(httpx, "get", mock_get)

    with pytest.raises(GitHubServiceError, match="timed out"):
        service.get_pull_request_diff(12)
