import pytest

from development_manager.core.tool import (
    ToolRegistry,
    ToolRequest,
)

from development_manager.tools import (
    register_all_tools,
)

from development_manager.tools.code_analysis_tool import (
    CodeAnalysisTool,
)

from development_manager.agents.base_agent import (
    AgentTask,
)

from development_manager.agents.architect_agent import (
    ArchitectAgent,
)

from development_manager.agents.developer_agent import (
    DeveloperAgent,
)

from development_manager.agents.security_agent import (
    SecurityAgent,
)

from development_manager.agents.testing_agent import (
    TestingAgent,
)


def make_registry():
    registry = ToolRegistry()

    register_all_tools(
        registry,
        code_analysis_enabled=True,
    )

    return registry


def test_optional_registration():
    registry = make_registry()

    assert isinstance(
        registry.get("code_analysis"),
        CodeAnalysisTool,
    )


def test_standard_registration_unchanged():
    registry = ToolRegistry()

    register_all_tools(registry)

    assert "code_analysis" not in registry.names()


async def test_code_analysis_tool():
    registry = make_registry()

    result = await registry.execute(
        ToolRequest(
            name="code_analysis",
            arguments={
                "sources": {
                    "core.py": "x = 1",
                    "worker.py": "import core",
                },
            },
        )
    )

    assert result.success
    assert result.output["analysis_complete"]

    assert (
        result.output["summary"]["module_count"] == 2
    )

    assert (
        result.output["summary"]["dependency_count"] == 1
    )


async def test_invalid_source_request():
    tool = CodeAnalysisTool()

    result = await tool.run(
        ToolRequest(
            name="code_analysis",
            arguments={
                "sources": "invalid",
            },
        )
    )

    assert not result.success


async def test_syntax_error_reported():
    tool = CodeAnalysisTool()

    result = await tool.run(
        ToolRequest(
            name="code_analysis",
            arguments={
                "sources": {
                    "broken.py": "def broken(:",
                },
            },
        )
    )

    assert result.success
    assert not result.output["analysis_complete"]

    assert result.output["summary"][
        "failed_modules"
    ] == ["broken"]


async def test_analysis_size_limit():
    tool = CodeAnalysisTool(max_total_chars=10)

    result = await tool.run(
        ToolRequest(
            name="code_analysis",
            arguments={
                "sources": {
                    "large.py": "x" * 11,
                },
            },
        )
    )

    assert not result.success


async def test_analysis_does_not_execute_source():
    tool = CodeAnalysisTool()

    result = await tool.run(
        ToolRequest(
            name="code_analysis",
            arguments={
                "sources": {
                    "main.py": (
                        "raise RuntimeError('Must not execute')"
                    ),
                },
            },
        )
    )

    assert result.success


async def test_quality_report():
    tool = CodeAnalysisTool()

    result = await tool.run(
        ToolRequest(
            name="code_analysis",
            arguments={
                "sources": {
                    "main.py": 'eval("123")',
                },
            },
        )
    )

    assert result.success

    assert result.output["summary"][
        "high_risk_findings"
    ] == 1


@pytest.mark.parametrize(
    "agent_class",
    [
        ArchitectAgent,
        DeveloperAgent,
        SecurityAgent,
        TestingAgent,
    ],
)
async def test_agent_code_analysis(agent_class):
    registry = make_registry()

    agent = agent_class(tools=registry)

    await agent.initialize()

    try:
        await agent.start()

        result = await agent.execute(
            AgentTask(
                task_id="CODE-ANALYSIS-001",
                description="Analyze project structure",
                context={
                    "tool": "code_analysis",
                    "arguments": {
                        "sources": {
                            "core.py": (
                                "def execute():\n"
                                "    return 42\n"
                            ),
                            "worker.py": "import core",
                        },
                    },
                },
            )
        )

        assert result.success
        assert result.output["tool"] == "code_analysis"

        report = result.output["output"]

        assert report["summary"]["module_count"] == 2
        assert report["summary"]["dependency_count"] == 1

    finally:
        await agent.stop()
