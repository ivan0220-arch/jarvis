import pytest

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)


@pytest.fixture
def analyzer():
    return PythonSourceAnalyzer()


def test_empty_source(analyzer):
    result = analyzer.analyze("")

    assert result.success
    assert result.symbols == ()
    assert result.imports == ()
    assert result.line_count == 0


def test_function_detection(analyzer):
    result = analyzer.analyze(
        "def calculate():\n"
        "    return 42\n"
    )

    symbol = result.symbols[0]

    assert symbol.name == "calculate"
    assert symbol.kind == "function"
    assert symbol.line == 1
    assert symbol.end_line == 2


def test_class_and_method_detection(analyzer):
    result = analyzer.analyze(
        "class Agent:\n"
        "    def execute(self):\n"
        "        pass\n"
    )

    assert [
        item.qualified_name
        for item in result.symbols
    ] == ["Agent", "Agent.execute"]


def test_async_function_detection(analyzer):
    result = analyzer.analyze(
        "async def execute():\n"
        "    pass\n"
    )

    assert result.symbols[0].kind == "async_function"


def test_nested_function_detection(analyzer):
    result = analyzer.analyze(
        "def outer():\n"
        "    def inner():\n"
        "        pass\n"
    )

    assert [
        item.qualified_name
        for item in result.symbols
    ] == ["outer", "outer.inner"]


def test_import_detection(analyzer):
    result = analyzer.analyze(
        "import os\n"
        "import pathlib as paths\n"
    )

    assert result.imports[0].module == "os"
    assert result.imports[1].module == "pathlib"
    assert result.imports[1].aliases == ("paths",)


def test_from_import_detection(analyzer):
    result = analyzer.analyze(
        "from pathlib import Path, PurePath as PP\n"
    )

    item = result.imports[0]

    assert item.module == "pathlib"
    assert item.names == ("Path", "PurePath")
    assert item.aliases == (None, "PP")


def test_relative_import_detection(analyzer):
    result = analyzer.analyze(
        "from ..core import events\n"
    )

    item = result.imports[0]

    assert item.module == "core"
    assert item.level == 2
    assert item.names == ("events",)


def test_syntax_error(analyzer):
    result = analyzer.analyze(
        "def broken(:\n"
    )

    assert result.success is False
    assert result.diagnostic is not None
    assert result.diagnostic.line == 1


def test_source_is_not_executed(analyzer):
    result = analyzer.analyze(
        "raise RuntimeError('Must not execute')\n"
    )

    assert result.success


def test_source_size_limit():
    analyzer = PythonSourceAnalyzer(
        max_source_chars=10
    )

    with pytest.raises(ValueError):
        analyzer.analyze("x" * 11)


def test_ast_node_limit():
    analyzer = PythonSourceAnalyzer(
        max_ast_nodes=3
    )

    with pytest.raises(ValueError):
        analyzer.analyze("x = 1 + 2 + 3")


def test_invalid_source_type(analyzer):
    with pytest.raises(TypeError):
        analyzer.analyze(None)


def test_filename_and_line_count(analyzer):
    result = analyzer.analyze(
        "x = 1\ny = 2\n",
        filename="example.py",
    )

    assert result.filename == "example.py"
    assert result.line_count == 2
