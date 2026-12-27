from __future__ import annotations

import ast

from dataclasses import dataclass

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)

from development_manager.intelligence.python_complexity_analysis import (
    PythonComplexityAnalyzer,
)


@dataclass(frozen=True, slots=True)
class QualityFinding:
    code: str
    severity: str
    message: str
    line: int
    symbol: str | None = None


@dataclass(frozen=True, slots=True)
class QualityReport:
    filename: str
    findings: tuple[QualityFinding, ...]

    @property
    def finding_count(self):
        return len(self.findings)

    @property
    def high_risk_count(self):
        return sum(
            item.severity == "high"
            for item in self.findings
        )

    def by_severity(self, severity):
        return tuple(
            item for item in self.findings
            if item.severity == severity
        )


class PythonQualityAnalyzer:
    def __init__(
        self,
        *,
        max_function_lines=80,
        max_complexity=10,
        max_nesting=4,
        parser=None,
    ):
        for value in (
            max_function_lines,
            max_complexity,
            max_nesting,
        ):
            if type(value) is not int or value < 1:
                raise ValueError("Invalid quality threshold")

        self.max_function_lines = max_function_lines
        self.max_complexity = max_complexity
        self.max_nesting = max_nesting

        self._parser = (
            parser if parser is not None
            else PythonSourceAnalyzer()
        )

        self._complexity = PythonComplexityAnalyzer(
            self._parser
        )

    @staticmethod
    def _broad_exception(node):
        if isinstance(node, ast.Name):
            return node.id in {
                "Exception", "BaseException"
            }

        if isinstance(node, ast.Tuple):
            return any(
                PythonQualityAnalyzer._broad_exception(item)
                for item in node.elts
            )

        return False

    def analyze(
        self,
        source: str,
        filename: str = "<source>",
    ) -> QualityReport:
        tree = self._parser.parse_tree(source, filename)

        return self.analyze_tree(tree, filename)

    def analyze_tree(
        self,
        tree: ast.Module,
        filename: str,
        complexity=None,
    ) -> QualityReport:
        findings = []

        def add(code, severity, message, line, symbol=None):
            findings.append(
                QualityFinding(
                    code, severity, message, line, symbol
                )
            )

        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    add(
                        "Q001", "high",
                        "Bare exception handler",
                        node.lineno,
                    )

                elif self._broad_exception(node.type):
                    add(
                        "Q002", "medium",
                        "Broad exception handler",
                        node.lineno,
                    )

                if node.body and all(
                    isinstance(item, ast.Pass)
                    for item in node.body
                ):
                    add(
                        "Q008", "medium",
                        "Exception silently ignored",
                        node.lineno,
                    )

            elif isinstance(node, (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
            )):
                defaults = (
                    list(node.args.defaults)
                    + list(node.args.kw_defaults)
                )

                for default in defaults:
                    if isinstance(default, (
                        ast.List,
                        ast.Dict,
                        ast.Set,
                        ast.ListComp,
                        ast.DictComp,
                        ast.SetComp,
                    )):
                        add(
                            "Q003", "high",
                            "Mutable default argument",
                            default.lineno,
                            node.name,
                        )

            elif isinstance(node, ast.Call):
                if (
                    isinstance(node.func, ast.Name)
                    and node.func.id in {"eval", "exec"}
                ):
                    add(
                        "Q004", "high",
                        "Dynamic execution requires review",
                        node.lineno,
                    )

            elif isinstance(node, ast.ImportFrom):
                if any(
                    alias.name == "*"
                    for alias in node.names
                ):
                    add(
                        "Q009", "medium",
                        "Wildcard import",
                        node.lineno,
                    )

        if complexity is None:
            complexity = self._complexity.analyze_tree(tree)

        for function in complexity.functions:
            if function.line_count > self.max_function_lines:
                add(
                    "Q005", "medium",
                    f"Function length: {function.line_count}",
                    function.line,
                    function.qualified_name,
                )

            if function.complexity > self.max_complexity:
                add(
                    "Q006", "high",
                    f"Function complexity: {function.complexity}",
                    function.line,
                    function.qualified_name,
                )

            if function.max_nesting > self.max_nesting:
                add(
                    "Q007", "medium",
                    f"Nesting depth: {function.max_nesting}",
                    function.line,
                    function.qualified_name,
                )

        return QualityReport(
            filename=filename,
            findings=tuple(sorted(
                findings,
                key=lambda item: (
                    item.line,
                    item.code,
                    item.symbol or "",
                ),
            )),
        )
