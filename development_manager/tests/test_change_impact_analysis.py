import pytest

from development_manager.intelligence.change_impact_analysis import (
    ChangeImpactAnalyzer,
)

from development_manager.intelligence.dependency_mapping import (
    DependencyGraph,
    DependencyGraphBuilder,
)

from development_manager.intelligence.project_structure_analysis import (
    ProjectStructureAnalyzer,
)

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)

from development_manager.intelligence.python_import_analysis import (
    PythonImportAnalyzer,
)


def make_analyzer(sources, missing=()):
    structure = ProjectStructureAnalyzer.summarize({
        "modules": {
            name: []
            for name in sources
        },
    })

    parser = PythonSourceAnalyzer()
    imports = PythonImportAnalyzer(structure)

    resolved = {
        name: imports.analyze(
            name,
            parser.analyze(source),
        )
        for name, source in sources.items()
        if name not in missing
    }

    graph = DependencyGraphBuilder().build(
        structure,
        resolved,
    )

    return ChangeImpactAnalyzer(structure, graph)


def test_direct_impact():
    analyzer = make_analyzer({
        "core": "",
        "worker": "import core",
        "other": "",
    })

    report = analyzer.analyze(("core",))

    assert report.direct_dependents == ("worker",)

    assert report.affected_modules == (
        "core", "worker"
    )


def test_transitive_impact():
    analyzer = make_analyzer({
        "core": "",
        "worker": "import core",
        "service": "import worker",
    })

    report = analyzer.analyze(("core",))

    assert report.direct_dependents == ("worker",)
    assert report.indirect_dependents == ("service",)
    assert report.affected_count == 3


def test_related_tests():
    analyzer = make_analyzer({
        "core": "",
        "worker": "import core",
        "tests.test_worker": "import worker",
    })

    report = analyzer.analyze(("core",))

    assert report.related_tests == (
        "tests.test_worker",
    )

    assert not report.requires_full_suite


def test_heuristic_test_matching():
    analyzer = make_analyzer({
        "core.application": "",
        "tests.test_application": "",
    })

    report = analyzer.analyze(
        ("core.application",)
    )

    assert report.heuristic_tests == (
        "tests.test_application",
    )


def test_windows_path_normalization():
    analyzer = make_analyzer({
        "core.application": "",
    })

    report = analyzer.analyze(
        (r"core\application.py",)
    )

    assert report.changed_modules == (
        "core.application",
    )


def test_multiple_changes():
    analyzer = make_analyzer({
        "core": "",
        "worker": "import core",
        "service": "import worker",
    })

    report = analyzer.analyze(
        ("worker", "core", "core")
    )

    assert report.changed_modules == (
        "core", "worker"
    )

    assert report.affected_count == 3


def test_unknown_change_requires_full_suite():
    analyzer = make_analyzer({"core": ""})

    report = analyzer.analyze(
        ("missing.py",)
    )

    assert report.unknown_changes == ("missing",)
    assert report.requires_full_suite


def test_incomplete_graph_requires_full_suite():
    analyzer = make_analyzer(
        {
            "core": "",
            "tests.test_core": "import core",
        },
        missing=("tests.test_core",),
    )

    report = analyzer.analyze(("core",))

    assert report.requires_full_suite

    assert (
        "Incomplete dependency analysis"
        in report.full_suite_reasons
    )


def test_package_initializer_impact():
    analyzer = make_analyzer({
        "app.__init__": "",
        "app.core": "",
        "app.worker": "import app.core",
        "tests.test_worker": "import app.worker",
    })

    report = analyzer.analyze(
        ("app.__init__",)
    )

    assert "app.core" in report.affected_modules
    assert "app.worker" in report.affected_modules

    assert report.suggested_tests == (
        "tests.test_worker",
    )

    assert report.requires_full_suite


def test_changed_test_is_selected():
    analyzer = make_analyzer({
        "core": "",
        "tests.test_core": "import core",
    })

    report = analyzer.analyze(
        ("tests.test_core",)
    )

    assert report.suggested_tests == (
        "tests.test_core",
    )


def test_conftest_requires_full_suite():
    analyzer = make_analyzer({
        "tests.conftest": "",
        "tests.test_core": "",
    })

    report = analyzer.analyze(
        ("tests.conftest",)
    )

    assert report.requires_full_suite

    assert (
        "Test infrastructure changed"
        in report.full_suite_reasons
    )


def test_no_related_tests_requires_full_suite():
    analyzer = make_analyzer({"core": ""})

    report = analyzer.analyze(("core",))

    assert report.suggested_tests == ()
    assert report.requires_full_suite


def test_circular_dependencies():
    analyzer = make_analyzer({
        "first": "import second",
        "second": "import first",
    })

    report = analyzer.analyze(("first",))

    assert report.affected_modules == (
        "first", "second"
    )


def test_mismatched_graph_rejected():
    structure = ProjectStructureAnalyzer.summarize({
        "modules": {"first": []}
    })

    graph = DependencyGraph(
        modules=("second",),
        edges=(),
    )

    with pytest.raises(ValueError):
        ChangeImpactAnalyzer(structure, graph)


@pytest.mark.parametrize(
    "invalid",
    [(), None, [], ("",), (123,)],
)
def test_invalid_changes(invalid):
    analyzer = make_analyzer({"core": ""})

    with pytest.raises(ValueError):
        analyzer.analyze(invalid)
