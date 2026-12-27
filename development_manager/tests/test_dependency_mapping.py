import pytest

from development_manager.intelligence.dependency_mapping import (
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
    ResolvedImport,
    ImportKind,
)


def build(sources):
    structure = ProjectStructureAnalyzer.summarize({
        "modules": {
            name: []
            for name in sources
        },
    })

    parser = PythonSourceAnalyzer()
    analyzer = PythonImportAnalyzer(structure)

    imports = {
        name: analyzer.analyze(
            name,
            parser.analyze(source),
        )
        for name, source in sources.items()
    }

    return DependencyGraphBuilder().build(
        structure,
        imports,
    )


def test_empty_graph():
    graph = build({})

    assert graph.modules == ()
    assert graph.edges == ()
    assert graph.cycles() == ()


def test_direct_dependencies():
    graph = build({
        "a": "import b",
        "b": "",
    })

    assert graph.dependencies("a") == ("b",)
    assert graph.dependencies("b") == ()


def test_reverse_dependencies():
    graph = build({
        "a": "import c",
        "b": "import c",
        "c": "",
    })

    assert graph.dependents("c") == ("a", "b")


def test_transitive_dependencies():
    graph = build({
        "a": "import b",
        "b": "import c",
        "c": "import d",
        "d": "",
    })

    assert graph.transitive_dependencies("a") == (
        "b", "c", "d"
    )


def test_transitive_dependents():
    graph = build({
        "a": "import b",
        "b": "import c",
        "c": "",
    })

    assert graph.transitive_dependents("c") == (
        "a", "b"
    )


def test_no_false_cycles():
    graph = build({
        "a": "import b\nimport c",
        "b": "import d",
        "c": "import d",
        "d": "",
    })

    assert graph.cycles() == ()


def test_circular_dependencies():
    graph = build({
        "a": "import b",
        "b": "import c",
        "c": "import a",
    })

    assert graph.cycles() == (
        ("a", "b", "c"),
    )

    assert graph.transitive_dependencies("a") == (
        "b", "c"
    )


def test_independent_cycles():
    graph = build({
        "a": "import b",
        "b": "import a",
        "c": "import d",
        "d": "import c",
        "e": "",
    })

    assert graph.cycles() == (
        ("a", "b"),
        ("c", "d"),
    )


def test_self_dependency():
    graph = build({"a": "import a"})

    assert graph.cycles() == (("a",),)
    assert graph.transitive_dependencies("a") == ()


def test_external_imports_excluded():
    graph = build({
        "main": "import os\nimport fastapi",
    })

    assert graph.edges == ()


def test_duplicate_edges_removed():
    graph = build({
        "a": "import b\nimport b",
        "b": "",
    })

    assert graph.edges == (("a", "b"),)


def test_unknown_module_rejected():
    graph = build({"a": ""})

    with pytest.raises(ValueError):
        graph.dependencies("unknown")


def test_unanalyzed_modules_reported():
    structure = ProjectStructureAnalyzer.summarize({
        "modules": {
            "a": [],
            "b": [],
        },
    })

    graph = DependencyGraphBuilder().build(
        structure,
        {"a": ()},
    )

    assert graph.unanalyzed_modules == ("b",)


def test_unmapped_namespace_target():
    structure = ProjectStructureAnalyzer.summarize({
        "modules": {
            "main": [],
            "namespace.module": [],
        },
    })

    imports = {
        "main": (
            ResolvedImport(
                requested="namespace",
                kind=ImportKind.INTERNAL,
                target="namespace",
                line=1,
            ),
        ),
        "namespace.module": (),
    }

    graph = DependencyGraphBuilder().build(
        structure,
        imports,
    )

    assert graph.edges == ()
    assert graph.unmapped_targets == (
        ("main", "namespace"),
    )


def test_large_dependency_chain():
    count = 1500

    sources = {
        f"module_{index}": (
            f"import module_{index + 1}"
            if index < count - 1
            else ""
        )
        for index in range(count)
    }

    graph = build(sources)

    assert len(
        graph.transitive_dependencies("module_0")
    ) == count - 1

    assert graph.cycles() == ()
