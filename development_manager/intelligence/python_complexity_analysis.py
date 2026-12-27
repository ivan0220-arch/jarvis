from __future__ import annotations

import ast

from dataclasses import dataclass

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)


@dataclass(frozen=True, slots=True)
class FunctionComplexity:
    name: str
    qualified_name: str
    line: int
    end_line: int
    complexity: int
    max_nesting: int
    is_async: bool

    @property
    def line_count(self) -> int:
        return self.end_line - self.line + 1

    @property
    def risk(self) -> str:
        if self.complexity <= 5:
            return "low"

        if self.complexity <= 10:
            return "moderate"

        if self.complexity <= 20:
            return "high"

        return "very_high"


@dataclass(frozen=True, slots=True)
class ComplexityReport:
    functions: tuple[FunctionComplexity, ...]

    @property
    def max_complexity(self) -> int:
        return max(
            (item.complexity for item in self.functions),
            default=0,
        )

    @property
    def average_complexity(self) -> float:
        if not self.functions:
            return 0.0

        return (
            sum(item.complexity for item in self.functions)
            / len(self.functions)
        )

    def above_threshold(self, threshold=10):
        return tuple(
            item for item in self.functions
            if item.complexity > threshold
        )


class PythonComplexityAnalyzer:
    _SCOPE_NODES = (
        ast.FunctionDef,
        ast.AsyncFunctionDef,
        ast.ClassDef,
        ast.Lambda,
    )

    _CONTROL_NODES = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.Try,
        ast.TryStar,
        ast.With,
        ast.AsyncWith,
        ast.Match,
    )

    _DECISION_NODES = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.IfExp,
        ast.ExceptHandler,
    )

    def __init__(
        self,
        parser: PythonSourceAnalyzer | None = None,
    ):
        self._parser = (
            parser
            if parser is not None
            else PythonSourceAnalyzer()
        )

    def _measure(self, function, qualified_name):
        complexity = 1
        max_nesting = 0

        pending = [
            (statement, 0)
            for statement in reversed(function.body)
        ]

        while pending:
            node, depth = pending.pop()

            if isinstance(node, self._SCOPE_NODES):
                continue

            if isinstance(node, self._DECISION_NODES):
                complexity += 1

            elif isinstance(node, ast.BoolOp):
                complexity += len(node.values) - 1

            elif isinstance(node, ast.comprehension):
                complexity += 1 + len(node.ifs)

            elif isinstance(node, ast.match_case):
                irrefutable = (
                    isinstance(node.pattern, ast.MatchAs)
                    and node.pattern.pattern is None
                    and node.guard is None
                )

                if not irrefutable:
                    complexity += 1

            child_depth = depth

            if isinstance(node, self._CONTROL_NODES):
                child_depth += 1
                max_nesting = max(
                    max_nesting,
                    child_depth,
                )

            for child in ast.iter_child_nodes(node):
                pending.append((child, child_depth))

        return FunctionComplexity(
            name=function.name,
            qualified_name=qualified_name,
            line=function.lineno,
            end_line=function.end_lineno or function.lineno,
            complexity=complexity,
            max_nesting=max_nesting,
            is_async=isinstance(
                function,
                ast.AsyncFunctionDef,
            ),
        )

    def analyze(
        self,
        source: str,
        filename: str = "<source>",
    ) -> ComplexityReport:
        tree = self._parser.parse_tree(source, filename)
        return self.analyze_tree(tree)

    def analyze_tree(self, tree: ast.Module) -> ComplexityReport:
        functions = []
        pending = [(tree, ())]

        while pending:
            node, scope = pending.pop()

            child_scope = scope

            if isinstance(node, ast.ClassDef):
                child_scope = (*scope, node.name)

            elif isinstance(node, (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
            )):
                child_scope = (*scope, node.name)

                functions.append(
                    self._measure(
                        node,
                        ".".join(child_scope),
                    )
                )

            children = list(ast.iter_child_nodes(node))

            for child in reversed(children):
                pending.append((child, child_scope))

        return ComplexityReport(
            functions=tuple(functions),
        )
