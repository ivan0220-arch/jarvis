import asyncio
import json

import httpx
import pytest

from development_manager.config.llm_config import (
    LLMRuntimeConfig,
)

from development_manager.core.tool import ToolRegistry

from development_manager.intelligence.project_analysis_service import (
    ProjectAnalysisService,
)

from development_manager.intelligence.hybrid_code_analysis import (
    HybridCodeAnalysisService,
)

from development_manager.knowledge.token_usage import (
    TokenUsageTracker,
)

from development_manager.security.path_policy import (
    FileAccessPolicy,
)

from development_manager.tools import register_all_tools


@pytest.fixture
async def system(tmp_path, monkeypatch):
    values = {
        "JARVIS_LLM_ENABLED": "1",
        "JARVIS_LLM_DEEPSEEK_ENABLED": "0",
        "JARVIS_LLM_OPENAI_ENABLED": "1",
        "JARVIS_DAILY_LLM_BUDGET_USD": "1.0",
        "OPENAI_INPUT_USD_PER_MTOK": "2",
        "OPENAI_OUTPUT_USD_PER_MTOK": "8",
        "OPENAI_API_KEY": "integration-test-key",
        "OPENAI_MODEL": "test-gpt-model",
    }

    for name, value in values.items():
        monkeypatch.setenv(name, value)

    project = tmp_path / "workspace"
    project.mkdir()

    (project / "private_core.py").write_text(
        'value = "private-test-value"\n',
        encoding="utf-8",
    )

    (project / "worker.py").write_text(
        "import private_core\n",
        encoding="utf-8",
    )

    tracker = TokenUsageTracker(
        tmp_path / "usage.sqlite3"
    )

    config = LLMRuntimeConfig.from_env()
    tools = ToolRegistry()

    register_all_tools(
        tools,
        llm_tool=config.build(tracker),
        code_analysis_enabled=True,
    )

    report = await ProjectAnalysisService(
        FileAccessPolicy(project)
    ).analyze()

    hybrid = HybridCodeAnalysisService(
        tools,
        approval_timeout=5,
    )

    return hybrid, report, tracker


def mock_http(monkeypatch, handler):
    original = httpx.AsyncClient

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(
            transport=httpx.MockTransport(handler),
            **kwargs,
        ),
    )


async def authorize(hybrid, report, grant=True):
    running = asyncio.create_task(
        hybrid.analyze(report)
    )

    async def wait_pending():
        while True:
            pending = hybrid.approval_system.list_pending()

            if pending:
                return pending[0]

            await asyncio.sleep(0.01)

    try:
        approval = await asyncio.wait_for(
            wait_pending(),
            timeout=3,
        )

        if grant:
            hybrid.approval_system.grant(
                approval.request_id
            )
        else:
            hybrid.approval_system.reject(
                approval.request_id
            )

        return await asyncio.wait_for(
            running,
            timeout=3,
        )

    finally:
        if not running.done():
            running.cancel()

            await asyncio.gather(
                running,
                return_exceptions=True,
            )


async def test_complete_hybrid_pipeline(
    system, monkeypatch
):
    hybrid, report, tracker = system
    calls = []

    def handler(request):
        calls.append(request)

        assert str(request.url) == (
            "https://api.openai.com/v1/responses"
        )

        payload = json.loads(request.content)

        assert "private_core" not in payload["input"]
        assert "private-test-value" not in payload["input"]

        assert tracker.reserved_cost() > 0

        return httpx.Response(
            200,
            json={
                "status": "completed",
                "model": "test-gpt-model",
                "output": [{
                    "type": "message",
                    "role": "assistant",
                    "content": [{
                        "type": "output_text",
                        "text": "Review M0001",
                    }],
                }],
                "usage": {
                    "input_tokens": 1000,
                    "output_tokens": 1000,
                },
            },
        )

    mock_http(monkeypatch, handler)

    result = await authorize(hybrid, report)

    assert result.success
    assert result.model == "test-gpt-model"
    assert result.advice == "Review M0001"

    assert len(calls) == 1
    assert tracker.total_cost() == pytest.approx(0.01)
    assert tracker.reserved_cost() == 0


async def test_rejected_request_never_reaches_api(
    system, monkeypatch
):
    hybrid, report, tracker = system

    def forbidden(request):
        pytest.fail("Unauthorized API request")

    mock_http(monkeypatch, forbidden)

    result = await authorize(
        hybrid, report, grant=False
    )

    assert not result.success
    assert tracker.total_cost() == 0
    assert tracker.reserved_cost() == 0


async def test_budget_limit_blocks_approved_request(
    system, monkeypatch
):
    hybrid, report, tracker = system

    assert tracker.reserve(1.0, 1.0)

    def forbidden(request):
        pytest.fail("Over-budget API request")

    mock_http(monkeypatch, forbidden)

    result = await authorize(hybrid, report)

    assert not result.success
    assert tracker.total_cost() == 0


async def test_api_failure_retains_reservation(
    system, monkeypatch
):
    hybrid, report, tracker = system

    mock_http(
        monkeypatch,
        lambda request: httpx.Response(503),
    )

    result = await authorize(hybrid, report)

    assert not result.success
    assert tracker.total_cost() == 0
    assert tracker.reserved_cost() > 0
