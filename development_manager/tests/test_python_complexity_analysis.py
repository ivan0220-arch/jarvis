import pytest

from development_manager.intelligence.python_complexity_analysis import (
    PythonComplexityAnalyzer,
)

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)


@pytest.fixture
def analyzer():
    return PythonComplexityAnalyzer()


def test_empty_source(analyzer):
    result = analyzer.analyze("")

    assert result.functions == ()
    assert result.max_complexity == 0
    assert result.average_complexity == 0


def test_simple_function(analyzer):
    result = analyzer.analyze(
        "def simple():\n"
        "    return 42\n"
    )

    function = result.functions[0]

    assert function.complexity == 1
    assert function.max_nesting == 0
    assert function.risk == "low"
    assert function.line_count == 2


def test_if_else(analyzer):
    result = analyzer.analyze(
        "def check(x):\n"
        "    if x:\n"
        "        return 1\n"
        "    else:\n"
        "        return 0\n"
    )

    assert result.functions[0].complexity == 2


def test_boolean_conditions(analyzer):
    result = analyzer.analyze(
        "def check(a, b, c):\n"
        "    if a and b and c:\n"
        "        return True\n"
    )

    assert result.functions[0].complexity == 4


def test_nested_control_structures(analyzer):
    result = analyzer.analyze(
        "def calculate(items):\n"
        "    for item in items:\n"
        "        if item:\n"
        "            while item > 0:\n"
        "                item -= 1\n"
    )

    function = result.functions[0]

    assert function.complexity == 4
    assert function.max_nesting == 3


def test_exception_handlers(analyzer):
    result = analyzer.analyze(
        "def execute():\n"
        "    try:\n"
        "        run()\n"
        "    except ValueError:\n"
        "        pass\n"
        "    except RuntimeError:\n"
        "        pass\n"
    )

    assert result.functions[0].complexity == 3


def test_comprehension(analyzer):
    result = analyzer.analyze(
        "def calculate(items):\n"
        "    return [x for x in items if x > 0]\n"
    )

    assert result.functions[0].complexity == 3


def test_conditional_expression(analyzer):
    result = analyzer.analyze(
        "def choose(x):\n"
        "    return 1 if x else 0\n"
    )

    assert result.functions[0].complexity == 2


def test_nested_functions_are_isolated(analyzer):
    result = analyzer.analyze(
        "def outer():\n"
        "    def inner(x):\n"
        "        if x:\n"
        "            return 1\n"
        "    return inner\n"
    )

    outer, inner = result.functions

    assert outer.complexity == 1
    assert inner.complexity == 2
    assert inner.qualified_name == "outer.inner"


def test_class_method(analyzer):
    result = analyzer.analyze(
        "class Agent:\n"
        "    def execute(self):\n"
        "        pass\n"
    )

    assert result.functions[0].qualified_name == "Agent.execute"


def test_async_function(analyzer):
    result = analyzer.analyze(
        "async def execute(items):\n"
        "    async for item in items:\n"
        "        pass\n"
    )

    assert result.functions[0].is_async
    assert result.functions[0].complexity == 2


def test_match_cases(analyzer):
    result = analyzer.analyze(
        "def check(value):\n"
        "    match value:\n"
        "        case 1:\n"
        "            return 'one'\n"
        "        case 2:\n"
        "            return 'two'\n"
        "        case _:\n"
        "            return 'other'\n"
    )

    assert result.functions[0].complexity == 3


def test_complexity_threshold(analyzer):
    source = "def complex_function(x):\n"

    for index in range(12):
        source += (
            f"    if x == {index}:\n"
            "        pass\n"
        )

    result = analyzer.analyze(source)

    assert result.max_complexity == 13
    assert result.functions[0].risk == "high"
    assert len(result.above_threshold()) == 1


def test_syntax_error(analyzer):
    with pytest.raises(SyntaxError):
        analyzer.analyze("def broken(:")


def test_analysis_limits():
    analyzer = PythonComplexityAnalyzer(
        PythonSourceAnalyzer(max_source_chars=10)
    )

    with pytest.raises(ValueError):
        analyzer.analyze("x" * 11)
