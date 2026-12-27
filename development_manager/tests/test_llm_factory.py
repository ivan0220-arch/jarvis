import pytest

from development_manager.core.tool import (
    ToolRegistry,
    ToolRequest,
)

from development_manager.intelligence.model_adapter import (
    LocalEchoAdapter,
)

from development_manager.intelligence.deepseek_adapter import (
    DeepSeekAdapter,
)

from development_manager.intelligence.openai_adapter import (
    OpenAIAdapter,
)

from development_manager.intelligence.llm_factory import (
    build_llm_tool,
)

from development_manager.knowledge.token_usage import (
    TokenUsageTracker,
)

from development_manager.tools import register_all_tools


@pytest.fixture
def tracker(tmp_path):
    return TokenUsageTracker(
        tmp_path / "usage.sqlite3"
    )


@pytest.fixture
def api_environment(monkeypatch):
    monkeypatch.setenv(
        "DEEPSEEK_API_KEY", "deepseek-test-key"
    )

    monkeypatch.setenv(
        "DEEPSEEK_MODEL", "deepseek-chat"
    )

    monkeypatch.setenv(
        "DEEPSEEK_INPUT_USD_PER_MTOK", "1"
    )

    monkeypatch.setenv(
        "DEEPSEEK_OUTPUT_USD_PER_MTOK", "4"
    )

    monkeypatch.setenv(
        "OPENAI_API_KEY", "openai-test-key"
    )

    monkeypatch.setenv(
        "OPENAI_MODEL", "test-gpt-model"
    )


def test_standard_registration_unchanged():
    registry = ToolRegistry()

    register_all_tools(registry)

    assert "llm" not in registry.names()


def test_optional_llm_registration():
    registry = ToolRegistry()

    llm = build_llm_tool()

    register_all_tools(
        registry,
        llm_tool=llm,
    )

    assert registry.get("llm") is llm


async def test_local_execution_without_keys(monkeypatch):
    monkeypatch.delenv(
        "OPENAI_API_KEY", raising=False
    )

    monkeypatch.delenv(
        "DEEPSEEK_API_KEY", raising=False
    )

    registry = ToolRegistry()

    register_all_tools(
        registry,
        llm_tool=build_llm_tool(),
    )

    result = await registry.execute(
        ToolRequest(
            name="llm",
            arguments={"prompt": "Local test"},
        )
    )

    assert result.success
    assert result.output["model"] == "local-echo-v1"


def test_api_keys_do_not_enable_providers(
    api_environment
):
    tool = build_llm_tool()

    assert isinstance(
        tool._adapter,
        LocalEchoAdapter,
    )

    assert tool._openai_adapter is None


def test_deepseek_configuration(
    tracker, api_environment
):
    tool = build_llm_tool(
        tracker,
        enable_deepseek=True,
        daily_budget_usd=1.0,
    )

    assert isinstance(
        tool._adapter,
        DeepSeekAdapter,
    )

    assert tool._openai_adapter is None


def test_openai_only_configuration(
    tracker, api_environment
):
    tool = build_llm_tool(
        tracker,
        enable_openai=True,
        daily_budget_usd=1.0,
        openai_pricing=(2.0, 8.0),
    )

    assert isinstance(
        tool._adapter,
        LocalEchoAdapter,
    )

    assert isinstance(
        tool._openai_adapter,
        OpenAIAdapter,
    )


def test_hybrid_configuration(
    tracker, api_environment
):
    tool = build_llm_tool(
        tracker,
        enable_deepseek=True,
        enable_openai=True,
        daily_budget_usd=1.0,
        openai_pricing=(2.0, 8.0),
    )

    assert isinstance(
        tool._adapter,
        DeepSeekAdapter,
    )

    assert isinstance(
        tool._openai_adapter,
        OpenAIAdapter,
    )

    assert tool._tracker is tracker


def test_cloud_requires_tracker(
    api_environment
):
    with pytest.raises(ValueError):
        build_llm_tool(
            enable_deepseek=True,
            daily_budget_usd=1.0,
        )


@pytest.mark.parametrize(
    "budget",
    [None, 0, -1, True, float("inf")],
)
def test_invalid_cloud_budget(
    tracker, api_environment, budget
):
    with pytest.raises(ValueError):
        build_llm_tool(
            tracker,
            enable_deepseek=True,
            daily_budget_usd=budget,
        )


def test_openai_requires_pricing(
    tracker, api_environment
):
    with pytest.raises(ValueError):
        build_llm_tool(
            tracker,
            enable_openai=True,
            daily_budget_usd=1.0,
        )


def test_openai_missing_key(
    tracker, api_environment, monkeypatch
):
    monkeypatch.delenv(
        "OPENAI_API_KEY", raising=False
    )

    with pytest.raises(RuntimeError):
        build_llm_tool(
            tracker,
            enable_openai=True,
            daily_budget_usd=1.0,
            openai_pricing=(2.0, 8.0),
        )


def test_deepseek_missing_key(
    tracker, api_environment, monkeypatch
):
    monkeypatch.delenv(
        "DEEPSEEK_API_KEY", raising=False
    )

    with pytest.raises(RuntimeError):
        build_llm_tool(
            tracker,
            enable_deepseek=True,
            daily_budget_usd=1.0,
        )
