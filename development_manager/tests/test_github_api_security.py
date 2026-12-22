from unittest.mock import Mock

import httpx
import pytest

from development_manager.integrations.github_config import GitHubConfig
from development_manager.integrations.github_service import (
    GitHubService,
    GitHubServiceError,
)


@pytest.fixture
def network(monkeypatch):
    request = Mock(
        return_value=httpx.Response(
            200,
            json={"number": 1},
        )
    )

    get = Mock(
        return_value=httpx.Response(200, text="diff")
    )

    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr(httpx, "get", get)

    return request, get


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv(
        "JARVIS_GITHUB_TOKEN",
        "test-private-token-123456789",
    )
    return GitHubService()


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner", "../other"),
        ("owner", "user/other"),
        ("owner", "user?param"),
        ("repository", ".."),
        ("repository", "repo/other"),
        ("repository", "repo?param=value"),
    ],
)
def test_invalid_repository_configuration(
    service, network, field, value
):
    with pytest.raises(GitHubServiceError):
        config = GitHubConfig(**{field: value})
        GitHubService(config).get_pull_request(1)

    network[0].assert_not_called()


@pytest.mark.parametrize(
    "token",
    ["   ", "token\ninjection", "token\rheader"],
)
def test_invalid_token(
    service, network, monkeypatch, token
):
    monkeypatch.setenv("JARVIS_GITHUB_TOKEN", token)

    with pytest.raises(GitHubServiceError):
        service.get_pull_request(1)

    network[0].assert_not_called()


@pytest.mark.parametrize("payload", [[], "error"])
def test_malformed_error_response(service, network, payload):
    network[0].return_value = httpx.Response(
        403,
        json=payload,
    )

    with pytest.raises(GitHubServiceError):
        service.get_pull_request(1)


def test_api_error_does_not_expose_token(service, network):
    token = service.config.token

    network[0].return_value = httpx.Response(
        403,
        json={"message": f"Authentication failed: {token}"},
    )

    with pytest.raises(GitHubServiceError) as error:
        service.get_pull_request(1)

    assert token not in str(error.value)


def test_redirect_response_rejected(service, network):
    network[0].return_value = httpx.Response(
        302,
        json={"number": 1},
        headers={"Location": "https://example.invalid"},
    )

    with pytest.raises(GitHubServiceError):
        service.get_pull_request(1)


def test_diff_redirect_rejected(service, network):
    network[1].return_value = httpx.Response(
        302,
        text="redirect",
        headers={"Location": "https://example.invalid"},
    )

    with pytest.raises(GitHubServiceError):
        service.get_pull_request_diff(1)


@pytest.mark.parametrize("state", [[], {}])
def test_invalid_state_type(service, network, state):
    with pytest.raises(GitHubServiceError):
        service.list_pull_requests(state)

    network[0].assert_not_called()


@pytest.mark.parametrize("method", [[], {}])
def test_invalid_merge_method_type(service, network, method):
    with pytest.raises(GitHubServiceError):
        service.merge_pull_request(1, method)

    network[0].assert_not_called()


def test_invalid_head_sha(service, network, monkeypatch):
    monkeypatch.setattr(
        service,
        "get_pull_request",
        Mock(
            return_value={
                "head": {"sha": "../invalid"}
            }
        ),
    )

    with pytest.raises(GitHubServiceError):
        service.get_pull_request_checks(1)

    network[0].assert_not_called()


def test_invalid_head_structure(
    service, network, monkeypatch
):
    monkeypatch.setattr(
        service,
        "get_pull_request",
        Mock(return_value={"head": None}),
    )

    with pytest.raises(GitHubServiceError):
        service.get_pull_request_checks(1)

    network[0].assert_not_called()
