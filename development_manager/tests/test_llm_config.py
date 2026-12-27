import pytest

from development_manager.config.llm_config import (
    LLMRuntimeConfig,
)

from development_manager.knowledge.token_usage import (
    TokenUsageTracker,
)


VARIABLES = (
    "JARVIS_LLM_ENABLED",
    "JARVIS_LLM_DEEPSEEK_ENABLED",
    "JARVIS_LLM_OPENAI_ENABLED",
    "JARVIS_DAILY_LLM_BUDGET_USD",
    "OPENAI_INPUT_USD_PER_MTOK",
    "OPENAI_OUTPUT_USD_PER_MTOK",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_MODEL",
    "DEEPSEEK_INPUT_USD_PER_MTOK",
    "DEEPSEEK_OUTPUT_USD_PER_MTOK",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_disabled_by_default():
    config = LLMRuntimeConfig.from_env()

    assert not config.enabled
    assert config.mode == "disabled"
    assert config.build() is None


def test_local_mode(monkeypatch):
    monkeypatch.setenv("JARVIS_LLM_ENABLED", "1")

    config = LLMRuntimeConfig.from_env()

    assert config.mode == "local"
    assert config.build() is not None


def test_master_switch_disables_cloud(monkeypatch):
    monkeypatch.setenv("JARVIS_LLM_ENABLED", "0")

    monkeypatch.setenv(
        "JARVIS_LLM_OPENAI_ENABLED", "1"
    )

    config = LLMRuntimeConfig.from_env()

    assert config.mode == "disabled"
    assert config.build() is None


def test_deepseek_mode(monkeypatch):
    monkeypatch.setenv("JARVIS_LLM_ENABLED", "1")

    monkeypatch.setenv(
        "JARVIS_LLM_DEEPSEEK_ENABLED", "1"
    )

    monkeypatch.setenv(
        "DEEPSEEK_INPUT_USD_PER_MTOK", "1"
    )

    monkeypatch.setenv(
        "DEEPSEEK_OUTPUT_USD_PER_MTOK", "4"
    )

    monkeypatch.setenv(
        "JARVIS_DAILY_LLM_BUDGET_USD", "2.5"
    )

    config = LLMRuntimeConfig.from_env()

    assert config.mode == "deepseek"
    assert config.daily_budget_usd == 2.5


def configure_openai(monkeypatch):
    values = {
        "JARVIS_LLM_ENABLED": "1",
        "JARVIS_LLM_OPENAI_ENABLED": "1",
        "JARVIS_DAILY_LLM_BUDGET_USD": "1.0",
        "OPENAI_INPUT_USD_PER_MTOK": "2",
        "OPENAI_OUTPUT_USD_PER_MTOK": "8",
        "OPENAI_API_KEY": "test-key",
        "OPENAI_MODEL": "test-model",
    }

    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_openai_mode(monkeypatch):
    configure_openai(monkeypatch)

    config = LLMRuntimeConfig.from_env()

    assert config.mode == "openai"
    assert config.openai_pricing == (2.0, 8.0)


def test_hybrid_mode(monkeypatch):
    configure_openai(monkeypatch)

    monkeypatch.setenv(
        "JARVIS_LLM_DEEPSEEK_ENABLED", "1"
    )

    monkeypatch.setenv(
        "DEEPSEEK_INPUT_USD_PER_MTOK", "1"
    )

    monkeypatch.setenv(
        "DEEPSEEK_OUTPUT_USD_PER_MTOK", "4"
    )

    config = LLMRuntimeConfig.from_env()

    assert config.mode == "hybrid"


def test_invalid_flag(monkeypatch):
    monkeypatch.setenv(
        "JARVIS_LLM_ENABLED", "invalid"
    )

    with pytest.raises(ValueError):
        LLMRuntimeConfig.from_env()


@pytest.mark.parametrize(
    "budget",
    ["0", "-1", "nan", "inf", "invalid"],
)
def test_invalid_budget(monkeypatch, budget):
    configure_openai(monkeypatch)

    monkeypatch.setenv(
        "JARVIS_DAILY_LLM_BUDGET_USD",
        budget,
    )

    with pytest.raises(ValueError):
        LLMRuntimeConfig.from_env()


def test_missing_budget(monkeypatch):
    configure_openai(monkeypatch)

    monkeypatch.delenv(
        "JARVIS_DAILY_LLM_BUDGET_USD"
    )

    with pytest.raises(ValueError):
        LLMRuntimeConfig.from_env()


def test_missing_openai_pricing(monkeypatch):
    configure_openai(monkeypatch)

    monkeypatch.delenv(
        "OPENAI_INPUT_USD_PER_MTOK"
    )

    with pytest.raises(ValueError):
        LLMRuntimeConfig.from_env()


def test_secret_not_stored_in_config(monkeypatch):
    configure_openai(monkeypatch)

    config = LLMRuntimeConfig.from_env()

    assert "test-key" not in repr(config)


def test_build_configured_provider(
    monkeypatch, tmp_path
):
    configure_openai(monkeypatch)

    tracker = TokenUsageTracker(
        tmp_path / "usage.sqlite3"
    )

    config = LLMRuntimeConfig.from_env()

    tool = config.build(tracker)

    assert tool._openai_adapter.model == "test-model"
    assert tool._tracker is tracker
    assert tool._daily_budget_usd == 1.0


def test_keys_alone_do_not_enable_cloud(monkeypatch):
    monkeypatch.setenv(
        "OPENAI_API_KEY", "test-key"
    )

    monkeypatch.setenv(
        "DEEPSEEK_API_KEY", "test-key"
    )

    config = LLMRuntimeConfig.from_env()

    assert config.mode == "disabled"
