import asyncio
import json

import pytest

from development_manager.core.tool import (
    Tool,
    ToolRegistry,
    ToolResult,
)

from development_manager.intelligence.code_analysis_report import (
    CodeAnalysisEngine,
)

from development_manager.intelligence.hybrid_code_analysis import (
    HybridCodeAnalysisService,
    HybridAnalysisError,
)


class FakeLLMTool(Tool):
    name = "llm"

    def __init__(self):
        self.calls = []
        self.fail = False

    async def run(self, request):
        self.calls.append(request)

        if self.fail:
            return ToolResult(
                tool=self.name,
                success=False,
                error="Insufficient budget",
            )

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "text": "Review module M0001",
                "model": "test-gpt-model",
                "tokens_in": 100,
                "tokens_out": 50,
            },
        )


@pytest.fixture
def report():
    return CodeAnalysisEngine().analyze({
        "private_core.py": (
            'private_value = "secret-test-value"\n'
            "def execute():\n"
            "    return private_value\n"
        ),
        "private_worker.py": "import private_core",
    })


@pytest.fixture
def service():
    tools = ToolRegistry()
    llm = FakeLLMTool()

    tools.register(llm)

    return (
        HybridCodeAnalysisService(
            tools,
            approval_timeout=5,
        ),
        llm,
    )


async def pending_request(service):
    async def wait():
        while True:
            pending = service.approval_system.list_pending()

            if pending:
                return pending[0]

            await asyncio.sleep(0.01)

    return await asyncio.wait_for(
        wait(),
        timeout=3,
    )


async def decide(service, report, grant=True):
    running = asyncio.create_task(
        service.analyze(report)
    )

    try:
        request = await pending_request(service)

        if grant:
            service.approval_system.grant(
                request.request_id
            )
        else:
            service.approval_system.reject(
                request.request_id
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


def test_anonymized_context(service, report):
    analyzer, _ = service

    context = analyzer.prepare(report)

    assert "private_core" not in context.prompt
    assert "private_worker" not in context.prompt
    assert "private_value" not in context.prompt
    assert "secret-test-value" not in context.prompt

    assert len(context.aliases) == 2


def test_anonymized_dependencies(service, report):
    analyzer, _ = service

    context = analyzer.prepare(report)
    payload = json.loads(context.prompt)

    assert payload["module_count"] == 2
    assert payload["edges"] == [
        ["M0002", "M0001"]
    ]


def test_context_digest_is_stable(service, report):
    analyzer, _ = service

    first = analyzer.prepare(report)
    second = analyzer.prepare(report)

    assert first.digest == second.digest


async def test_no_request_before_approval(
    service, report, monkeypatch
):
    monkeypatch.setenv(
        "DM_AUTO_APPROVE", "1"
    )

    analyzer, llm = service

    running = asyncio.create_task(
        analyzer.analyze(report)
    )

    try:
        approval = await pending_request(analyzer)

        assert llm.calls == []

        analyzer.approval_system.reject(
            approval.request_id
        )

        result = await asyncio.wait_for(
            running,
            timeout=3,
        )

        assert not result.success
        assert llm.calls == []

    finally:
        if not running.done():
            running.cancel()

            await asyncio.gather(
                running,
                return_exceptions=True,
            )


async def test_approved_analysis(service, report):
    analyzer, llm = service

    result = await decide(analyzer, report)

    assert result.success
    assert result.model == "test-gpt-model"
    assert result.tokens_in == 100
    assert result.tokens_out == 50

    assert len(llm.calls) == 1

    request = llm.calls[0]

    assert request.arguments["provider"] == "openai"

    assert request.arguments["prompt"] == (
        analyzer.prepare(report).prompt
    )


async def test_rejected_analysis(service, report):
    analyzer, llm = service

    result = await decide(
        analyzer, report, grant=False
    )

    assert not result.success
    assert llm.calls == []


async def test_approval_timeout(report):
    tools = ToolRegistry()
    llm = FakeLLMTool()
    tools.register(llm)

    analyzer = HybridCodeAnalysisService(
        tools,
        approval_timeout=0.1,
    )

    result = await asyncio.wait_for(
        analyzer.analyze(report),
        timeout=3,
    )

    assert not result.success
    assert llm.calls == []


async def test_budget_failure(service, report):
    analyzer, llm = service

    llm.fail = True

    result = await decide(analyzer, report)

    assert not result.success
    assert result.error == "Insufficient budget"
    assert len(llm.calls) == 1


async def test_oversized_context_not_sent(report):
    tools = ToolRegistry()

    llm = FakeLLMTool()
    tools.register(llm)

    analyzer = HybridCodeAnalysisService(
        tools,
        max_context_chars=10,
    )

    with pytest.raises(HybridAnalysisError):
        await analyzer.analyze(report)

    assert llm.calls == []


async def test_cancelled_approval_not_sent(
    service, report
):
    analyzer, llm = service

    running = asyncio.create_task(
        analyzer.analyze(report)
    )

    await pending_request(analyzer)

    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running

    assert llm.calls == []
