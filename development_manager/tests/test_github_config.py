import pytest

from development_manager.integrations.github_config import GitHubConfig


def test_repository_is_fixed():
    config = GitHubConfig()

    assert config.owner == "ivan0220-arch"
    assert config.repository == "jarvis"
    assert config.full_name == "ivan0220-arch/jarvis"
    assert config.base_branch == "main"


def test_token_reads_environment(monkeypatch):
    monkeypatch.setenv("JARVIS_GITHUB_TOKEN", "test-token")

    config = GitHubConfig()

    assert config.token == "test-token"


def test_token_is_empty_when_not_configured(monkeypatch):
    monkeypatch.delenv("JARVIS_GITHUB_TOKEN", raising=False)

    config = GitHubConfig()

    assert config.token == ""
