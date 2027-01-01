import pytest

from development_manager.intelligence.code_analysis_report import CodeAnalysisEngine
from development_manager.execution.testing_registry import TestRegistry as Registry
from development_manager.execution.testing_dependency_index import TestDependencyIndex as Index


SOURCES = {
    "jarvis/__init__.py": "",
    "jarvis/tests/__init__.py": "",
    "jarvis/core.py": "value = 42",
    "jarvis/bridge.py": "from jarvis.core import value",
    "jarvis/tests/test_direct.py": (
        "from jarvis.core import value\ndef test_a(): pass"
    ),
    "jarvis/tests/test_indirect.py": (
        "from jarvis.bridge import value\ndef test_b(): pass"
    ),
    "jarvis/tests/test_unrelated.py": "def test_c(): pass",
}

DIRECT = "jarvis/tests/test_direct.py"
INDIRECT = "jarvis/tests/test_indirect.py"
UNRELATED = "jarvis/tests/test_unrelated.py"


def analyze(sources):
    return CodeAnalysisEngine(
        max_modules=20, max_total_chars=10000
    ).analyze(sources)


def registry(paths=(DIRECT, INDIRECT, UNRELATED)):
    return Registry("a" * 40, {
        path: SOURCES[path].encode()
        for path in paths
    })


def test_direct_dependencies():
    index = Index(analyze(SOURCES), registry())

    assert index.direct_tests("jarvis.core") == (DIRECT,)


def test_transitive_dependencies():
    index = Index(analyze(SOURCES), registry())

    assert index.transitive_tests("jarvis.core") == (DIRECT, INDIRECT)
    assert UNRELATED not in index.transitive_tests("jarvis.core")
    assert index.complete


def test_uncataloged_module():
    index = Index(
        analyze(SOURCES),
        registry((DIRECT, INDIRECT)),
    )

    assert index.uncataloged_modules == ("jarvis.tests.test_unrelated",)
    assert not index.complete


def test_unmapped_file():
    files = {path: SOURCES[path].encode()
             for path in (DIRECT, INDIRECT, UNRELATED)}

    files["tests/test_missing.py"] = b"def test_missing(): pass"

    index = Index(analyze(SOURCES), Registry("a" * 40, files))

    assert index.unmapped_files == ("tests/test_missing.py",)
    assert not index.complete


def test_incomplete_analysis():
    sources = dict(SOURCES)
    sources["jarvis/broken.py"] = "def broken(:"

    index = Index(analyze(sources), registry())

    assert not index.complete


def test_unknown_module():
    index = Index(analyze(SOURCES), registry())

    with pytest.raises(ValueError):
        index.transitive_tests("unknown.module")
