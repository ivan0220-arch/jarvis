import json

import pytest

from development_manager.intelligence.code_analysis_report import (
    CodeAnalysisEngine,
)

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)


def test_empty_project():
    report = CodeAnalysisEngine().analyze({})

    assert report.successful_modules == 0
    assert report.total_lines == 0
    assert report.graph.edges == ()


def test_combined_analysis():
    report = CodeAnalysisEngine().analyze({
        "core.py": "def execute():\n    return 42\n",
        "worker.py": "import core\n",
    })

    assert report.successful_modules == 2

    assert report.graph.edges == (
        ("worker", "core"),
    )

    assert report.modules[0].source.symbols[0].name == "execute"
    assert report.modules[0].complexity.max_complexity == 1


def test_syntax_error():
    report = CodeAnalysisEngine().analyze({
        "broken.py": "def broken(:",
        "valid.py": "value = 42",
    })

    assert report.successful_modules == 1
    assert report.failed_modules == ("broken",)
    assert report.graph.unanalyzed_modules == ("broken",)


def test_quality_findings():
    report = CodeAnalysisEngine().analyze({
        "main.py": 'eval("123")',
    })

    assert report.quality_findings == 1
    assert report.high_risk_findings == 1


def test_dependency_cycles():
    report = CodeAnalysisEngine().analyze({
        "first.py": "import second",
        "second.py": "import first",
    })

    assert report.graph.cycles() == (
        ("first", "second"),
    )


def test_relative_imports():
    report = CodeAnalysisEngine().analyze({
        "app/__init__.py": "",
        "app/core.py": "",
        "app/worker.py": "from . import core",
    })

    assert report.graph.dependencies(
        "app.worker"
    ) == ("app.core",)


def test_windows_paths():
    report = CodeAnalysisEngine().analyze({
        r"app\core.py": "",
        r"app\worker.py": "from . import core",
    })

    assert report.successful_modules == 2

    assert (
        "app.worker", "app.core"
    ) in report.graph.edges


def test_json_serialization():
    report = CodeAnalysisEngine().analyze({
        "main.py": "import os",
    })

    data = json.loads(
        json.dumps(report.to_dict())
    )

    assert data["summary"]["module_count"] == 1


def test_raw_source_is_not_included():
    secret = "private-test-value"

    report = CodeAnalysisEngine().analyze({
        "main.py": f'value = "{secret}"',
    })

    assert secret not in json.dumps(
        report.to_dict()
    )


def test_single_ast_parse(monkeypatch):
    parser = PythonSourceAnalyzer()
    original = parser.parse_tree
    calls = []

    def parse(source, filename):
        calls.append(filename)

        return original(source, filename)

    monkeypatch.setattr(
        parser, "parse_tree", parse
    )

    CodeAnalysisEngine(parser=parser).analyze({
        "first.py": "x = 1",
        "second.py": "x = 2",
    })

    assert calls == ["first", "second"]


def test_module_limit():
    with pytest.raises(ValueError):
        CodeAnalysisEngine(max_modules=1).analyze({
            "first.py": "",
            "second.py": "",
        })


def test_total_source_limit():
    with pytest.raises(ValueError):
        CodeAnalysisEngine(max_total_chars=5).analyze({
            "main.py": "value = 42",
        })


def test_invalid_source_type():
    with pytest.raises(TypeError):
        CodeAnalysisEngine().analyze({
            "main.py": None,
        })


def test_module_analysis_limit():
    parser = PythonSourceAnalyzer(
        max_source_chars=5
    )

    report = CodeAnalysisEngine(
        parser=parser
    ).analyze({
        "large.py": "value = 42",
        "small.py": "x = 1",
    })

    assert report.failed_modules == ("large",)
    assert report.successful_modules == 1
