import pytest

from development_manager.core.tool import (
    Tool,
    ToolRegistry,
    ToolResult,
)

from development_manager.intelligence.project_structure_analysis import (
    ProjectStructureAnalyzer,
    ProjectStructureError,
)


class FakeScanner(Tool):
    name = "project_scan"

    def __init__(self, output=None, success=True):
        self.output = output
        self.success = success
        self.requests = []

    async def run(self, request):
        self.requests.append(request)

        return ToolResult(
            tool=self.name,
            success=self.success,
            output=self.output,
        )


def make_analyzer(output=None, success=True):
    registry = ToolRegistry()

    scanner = FakeScanner(output, success)

    registry.register(scanner)

    return ProjectStructureAnalyzer(registry), scanner


async def test_empty_project():
    analyzer, _ = make_analyzer({"modules": {}})

    result = await analyzer.analyze()

    assert result.module_count == 0
    assert result.packages == ()
    assert result.test_modules == ()


async def test_existing_scanner_is_used():
    analyzer, scanner = make_analyzer({
        "modules": {
            "core.application": ["asyncio"],
        },
    })

    result = await analyzer.analyze("project")

    assert result.module_count == 1
    assert len(scanner.requests) == 1

    assert scanner.requests[0].arguments == {
        "root": "project",
    }


async def test_source_and_test_classification():
    analyzer, _ = make_analyzer({
        "modules": {
            "core.application": [],
            "tests.test_application": [],
            "tests.conftest": [],
            "main": [],
        },
    })

    result = await analyzer.analyze()

    assert result.module_count == 4
    assert len(result.source_modules) == 2
    assert len(result.test_modules) == 2


async def test_package_detection():
    analyzer, _ = make_analyzer({
        "modules": {
            "core.__init__": [],
            "core.application": [],
            "agents.__init__": [],
            "agents.base_agent": [],
        },
    })

    result = await analyzer.analyze()

    assert result.packages == ("agents", "core")
    assert result.get_module("core.__init__").is_package
    assert not result.get_module("core.application").is_package


async def test_imports_are_normalized():
    analyzer, _ = make_analyzer({
        "modules": {
            "core.application": [
                "logging",
                "asyncio",
                "logging",
            ],
        },
    })

    result = await analyzer.analyze()

    assert result.get_module(
        "core.application"
    ).imports == ("asyncio", "logging")


async def test_results_are_sorted():
    analyzer, _ = make_analyzer({
        "modules": {
            "zeta": [],
            "alpha": [],
            "beta": [],
        },
    })

    result = await analyzer.analyze()

    assert [
        module.name for module in result.modules
    ] == ["alpha", "beta", "zeta"]


async def test_missing_module():
    analyzer, _ = make_analyzer({"modules": {}})

    result = await analyzer.analyze()

    with pytest.raises(ProjectStructureError):
        result.get_module("unknown")


async def test_scan_failure():
    analyzer, _ = make_analyzer(success=False)

    with pytest.raises(ProjectStructureError):
        await analyzer.analyze()


@pytest.mark.parametrize(
    "output",
    [
        None,
        [],
        {},
        {"modules": []},
        {"modules": {"main": "invalid"}},
        {"modules": {"main": [123]}},
        {"modules": {"": []}},
    ],
)
async def test_invalid_scan_output(output):
    analyzer, _ = make_analyzer(output)

    with pytest.raises(ProjectStructureError):
        await analyzer.analyze()


async def test_real_project_scanner(tmp_path, monkeypatch):
    from development_manager.tools import register_all_tools

    monkeypatch.chdir(tmp_path)

    package = tmp_path / "example_package"
    package.mkdir()

    (package / "__init__.py").write_text(
        "",
        encoding="utf-8",
    )

    (package / "module.py").write_text(
        "import os\n"
        "def calculate():\n"
        "    return 42\n",
        encoding="utf-8",
    )

    registry = ToolRegistry()
    register_all_tools(registry)

    analyzer = ProjectStructureAnalyzer(registry)

    result = await analyzer.analyze(".")

    assert result.module_count == 2

    assert result.get_module(
        "example_package.module"
    ).imports == ("os",)

    assert "example_package" in result.packages


@pytest.mark.parametrize(
    "raw_name,expected",
    [
        (r"core\application.py", "core.application"),
        ("core/application.py", "core.application"),
        ("main.py", "main"),
    ],
)
def test_module_path_normalization(raw_name, expected):
    result = ProjectStructureAnalyzer.summarize({
        "modules": {
            raw_name: ["asyncio"],
        },
    })

    assert result.module_count == 1
    assert result.get_module(expected).name == expected


def test_duplicate_normalized_modules():
    with pytest.raises(ProjectStructureError):
        ProjectStructureAnalyzer.summarize({
            "modules": {
                r"core\application.py": [],
                "core/application.py": [],
            },
        })
