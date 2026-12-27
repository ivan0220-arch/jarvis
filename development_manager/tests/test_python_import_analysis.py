import pytest

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)

from development_manager.intelligence.project_structure_analysis import (
    ProjectStructureAnalyzer,
)

from development_manager.intelligence.python_import_analysis import (
    PythonImportAnalyzer,
    ImportKind as Kind,
)


@pytest.fixture
def analyzer():
    structure = ProjectStructureAnalyzer.summarize({
        "modules": {
            "app/__init__.py": [],
            "app/main.py": [],
            "app/utils.py": [],
            "app/core/__init__.py": [],
            "app/core/events.py": [],
            "app/core/worker.py": [],
            "namespace/module.py": [],
        },
    })

    return PythonImportAnalyzer(structure)


def analyze(analyzer, source, module="app.main"):
    parsed = PythonSourceAnalyzer().analyze(source)

    return analyzer.analyze(module, parsed)


def test_internal_import(analyzer):
    result = analyze(analyzer, "import app.utils")

    assert result[0].kind == Kind.INTERNAL
    assert result[0].target == "app.utils"


def test_standard_library_import(analyzer):
    result = analyze(analyzer, "import asyncio")

    assert result[0].kind == Kind.STDLIB
    assert result[0].target == "asyncio"


def test_external_import(analyzer):
    result = analyze(analyzer, "import fastapi")

    assert result[0].kind == Kind.EXTERNAL


def test_missing_internal_module(analyzer):
    result = analyze(analyzer, "import app.missing")

    assert result[0].kind == Kind.UNRESOLVED
    assert result[0].target is None


def test_from_import_module(analyzer):
    result = analyze(
        analyzer,
        "from app import utils",
    )

    assert result[0].kind == Kind.INTERNAL
    assert result[0].target == "app.utils"


def test_from_import_symbol(analyzer):
    result = analyze(
        analyzer,
        "from app.utils import calculate",
    )

    assert result[0].kind == Kind.INTERNAL
    assert result[0].target == "app.utils"


def test_relative_import(analyzer):
    result = analyze(
        analyzer,
        "from . import utils",
    )

    assert result[0].target == "app.utils"


def test_parent_relative_import(analyzer):
    result = analyze(
        analyzer,
        "from .. import utils",
        module="app.core.worker",
    )

    assert result[0].target == "app.utils"


def test_package_init_relative_import(analyzer):
    result = analyze(
        analyzer,
        "from . import events",
        module="app.core.__init__",
    )

    assert result[0].target == "app.core.events"


def test_relative_import_beyond_package(analyzer):
    result = analyze(
        analyzer,
        "from ... import missing",
    )

    assert result[0].kind == Kind.UNRESOLVED


def test_alias_preserved(analyzer):
    result = analyze(
        analyzer,
        "import app.utils as helpers",
    )

    assert result[0].alias == "helpers"


def test_namespace_package(analyzer):
    result = analyze(
        analyzer,
        "import namespace",
    )

    assert result[0].kind == Kind.INTERNAL
    assert result[0].target == "namespace"


def test_absolute_package_resolves_init(analyzer):
    result = analyze(analyzer, "import app.core")

    assert result[0].target == "app.core.__init__"


def test_multiple_imports(analyzer):
    result = analyze(
        analyzer,
        "import os\n"
        "import app.utils\n"
        "import fastapi\n"
        "import app.missing\n"
    )

    assert [item.kind for item in result] == [
        Kind.STDLIB,
        Kind.INTERNAL,
        Kind.EXTERNAL,
        Kind.UNRESOLVED,
    ]


def test_invalid_source_rejected(analyzer):
    with pytest.raises(ValueError):
        analyze(analyzer, "def broken(:")


def test_local_module_shadows_standard_library():
    structure = ProjectStructureAnalyzer.summarize({
        "modules": {
            "main.py": [],
            "logging.py": [],
        },
    })

    analyzer = PythonImportAnalyzer(structure)

    result = analyze(
        analyzer,
        "import logging",
        module="main",
    )

    assert result[0].kind == Kind.INTERNAL
