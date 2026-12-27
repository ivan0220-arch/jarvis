import pytest

from development_manager.intelligence.python_quality_analysis import (
    PythonQualityAnalyzer,
)


@pytest.mark.parametrize(
    "source,expected",
    [
        ("x = 1", set()),
        ("try:\n    run()\nexcept:\n    handle()", {"Q001"}),
        ("try:\n    run()\nexcept Exception:\n    handle()", {"Q002"}),
        ("try:\n    run()\nexcept ValueError:\n    handle()", set()),
        ("def f(x=[]):\n    return x", {"Q003"}),
        ("def f(x={}):\n    return x", {"Q003"}),
        ("def f(x={1,2}):\n    return x", {"Q003"}),
        ("def f(x=[v for v in range(3)]):\n    return x", {"Q003"}),
        ("def f(*, x=[]):\n    return x", {"Q003"}),
        ('eval("1")', {"Q004"}),
        ('exec("x=1")', {"Q004"}),
        ("try:\n    run()\nexcept ValueError:\n    pass", {"Q008"}),
        ("from math import *", {"Q009"}),
    ],
)
def test_quality_rules(source, expected):
    report = PythonQualityAnalyzer().analyze(source)

    assert {
        item.code for item in report.findings
    } == expected


def test_long_function():
    report = PythonQualityAnalyzer(
        max_function_lines=2
    ).analyze(
        "def f():\n"
        "    a = 1\n"
        "    return a\n"
    )

    assert "Q005" in {
        item.code for item in report.findings
    }


def test_high_complexity():
    report = PythonQualityAnalyzer(
        max_complexity=1
    ).analyze(
        "def f(x):\n"
        "    if x:\n"
        "        return 1\n"
    )

    assert "Q006" in {
        item.code for item in report.findings
    }


def test_deep_nesting():
    report = PythonQualityAnalyzer(
        max_nesting=1
    ).analyze(
        "def f(x):\n"
        "    if x:\n"
        "        while x:\n"
        "            x -= 1\n"
    )

    assert "Q007" in {
        item.code for item in report.findings
    }


def test_report_metadata():
    report = PythonQualityAnalyzer().analyze(
        'eval("123")\nfrom math import *',
        filename="example.py",
    )

    assert report.filename == "example.py"
    assert report.finding_count == 2
    assert report.high_risk_count == 1
    assert len(report.by_severity("medium")) == 1


def test_invalid_syntax():
    with pytest.raises(SyntaxError):
        PythonQualityAnalyzer().analyze("def broken(:")


def test_invalid_threshold():
    with pytest.raises(ValueError):
        PythonQualityAnalyzer(max_nesting=0)
