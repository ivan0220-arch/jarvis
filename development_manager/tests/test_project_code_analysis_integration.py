import pytest

from development_manager.core.tool import (
    ToolRegistry,
    ToolRequest,
)

from development_manager.security.path_policy import (
    FileAccessPolicy,
)

from development_manager.intelligence.project_analysis_service import (
    ProjectAnalysisService,
    ProjectAnalysisError,
)

from development_manager.tools.deterministic import (
    ProjectScanTool,
)

from development_manager.tools import register_all_tools

from development_manager.agents.architect_agent import (
    ArchitectAgent,
)

from development_manager.agents.base_agent import (
    AgentTask,
)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "core.py").write_text(
        "def execute():\n"
        "    return 42\n",
        encoding="utf-8",
    )

    (tmp_path / "worker.py").write_text(
        "import core\n",
        encoding="utf-8",
    )

    return tmp_path


async def test_real_project_analysis(project):
    service = ProjectAnalysisService(
        FileAccessPolicy(project)
    )

    report = await service.analyze()

    assert report.successful_modules == 2

    assert report.graph.edges == (
        ("worker", "core"),
    )


async def test_standard_scanner_does_not_expose_sources(project):
    scanner = ProjectScanTool(
        policy=FileAccessPolicy(project)
    )

    result = await scanner.run(
        ToolRequest(name="project_scan")
    )

    assert result.success
    assert "sources" not in result.output


async def test_non_python_files_excluded(project):
    (project / "notes.txt").write_text(
        "Private notes",
        encoding="utf-8",
    )

    service = ProjectAnalysisService(
        FileAccessPolicy(project)
    )

    report = await service.analyze()

    assert report.structure.module_count == 2


async def test_sensitive_directory_excluded(project):
    hidden = project / ".venv"
    hidden.mkdir()

    (hidden / "private.py").write_text(
        "x = 1",
        encoding="utf-8",
    )

    service = ProjectAnalysisService(
        FileAccessPolicy(project)
    )

    report = await service.analyze()

    assert report.structure.module_count == 2


async def test_outside_workspace_rejected(project):
    service = ProjectAnalysisService(
        FileAccessPolicy(project)
    )

    with pytest.raises(ProjectAnalysisError):
        await service.analyze(project.parent)


async def test_invalid_python_reported(project):
    (project / "broken.py").write_text(
        "def broken(:",
        encoding="utf-8",
    )

    service = ProjectAnalysisService(
        FileAccessPolicy(project)
    )

    report = await service.analyze()

    assert report.successful_modules == 2
    assert report.failed_modules == ("broken",)


async def test_file_limit(project):
    service = ProjectAnalysisService(
        FileAccessPolicy(project),
        max_files=1,
    )

    with pytest.raises(ProjectAnalysisError):
        await service.analyze()


async def test_byte_limit(project):
    service = ProjectAnalysisService(
        FileAccessPolicy(project),
        max_total_bytes=5,
    )

    with pytest.raises(ProjectAnalysisError):
        await service.analyze()


async def test_project_analysis_tool(project, monkeypatch):
    monkeypatch.chdir(project)

    tools = ToolRegistry()

    register_all_tools(
        tools,
        code_analysis_enabled=True,
    )

    result = await tools.execute(
        ToolRequest(
            name="project_code_analysis",
            arguments={"root": "."},
        )
    )

    assert result.success
    assert result.output["summary"]["module_count"] == 2
    assert "sources" not in result.output


async def test_architect_analyzes_workspace(
    project, monkeypatch
):
    monkeypatch.chdir(project)

    tools = ToolRegistry()

    register_all_tools(
        tools,
        code_analysis_enabled=True,
    )

    agent = ArchitectAgent(tools=tools)

    await agent.initialize()

    try:
        await agent.start()

        result = await agent.execute(
            AgentTask(
                task_id="PROJECT-ANALYSIS-001",
                description="Analyze project workspace",
                context={
                    "tool": "project_code_analysis",
                    "arguments": {"root": "."},
                },
            )
        )

        assert result.success

        report = result.output["output"]

        assert report["summary"]["module_count"] == 2
        assert report["summary"]["dependency_count"] == 1

    finally:
        await agent.stop()
