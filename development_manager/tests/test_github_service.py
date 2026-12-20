import httpx
import pytest

from development_manager.integrations.github_config import GitHubConfig
from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("JARVIS_GITHUB_TOKEN", "test-token")
    return GitHubService(GitHubConfig())


def test_create_pull_request(service, monkeypatch):
    def mock_request(method, url, **kwargs):
        assert method == "POST"
        assert url.endswith("/repos/ivan0220-arch/jarvis/pulls")
        assert kwargs["json"]["base"] == "main"
        assert kwargs["json"]["head"] == "feature/test"

        return httpx.Response(
            201,
            json={"number": 12, "html_url": "https://github.com/ivan0220-arch/jarvis/pull/12"},
        )

    monkeypatch.setattr(httpx, "request", mock_request)

    result = service.create_pull_request(
        title="Test PR",
        body="Test description",
        head="feature/test",
    )

    assert result["number"] == 12


def test_get_pull_request(service, monkeypatch):
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(200, json={"number": 5}),
    )

    assert service.get_pull_request(5)["number"] == 5


def test_list_pull_requests(service, monkeypatch):
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(200, json=[{"number": 1}]),
    )

    assert len(service.list_pull_requests()) == 1


def test_token_required(monkeypatch):
    monkeypatch.delenv("JARVIS_GITHUB_TOKEN", raising=False)

    with pytest.raises(GitHubServiceError, match="token"):
        GitHubService().get_pull_request(1)


def test_invalid_pull_request_number(service):
    with pytest.raises(GitHubServiceError, match="Invalid"):
        service.get_pull_request(0)


def test_invalid_pull_request_state(service):
    with pytest.raises(GitHubServiceError, match="Invalid"):
        service.list_pull_requests("pending")


def test_empty_pull_request_title(service):
    with pytest.raises(GitHubServiceError, match="title"):
        service.create_pull_request("", "body", "feature/test")


def test_github_api_error(service, monkeypatch):
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(
            404,
            json={"message": "Not Found"},
        ),
    )

    with pytest.raises(GitHubServiceError, match="404"):
        service.get_pull_request(1)
