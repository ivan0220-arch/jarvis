from __future__ import annotations

import ast

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SourceSymbol:
    name: str
    qualified_name: str
    kind: str
    line: int
    end_line: int


@dataclass(frozen=True, slots=True)
class SourceImport:
    module: str
    names: tuple[str, ...]
    aliases: tuple[str | None, ...]
    level: int
    line: int
    kind: str = "import"


@dataclass(frozen=True, slots=True)
class SyntaxDiagnostic:
    message: str
    line: int | None
    column: int | None


@dataclass(frozen=True, slots=True)
class SourceAnalysis:
    filename: str
    success: bool
    line_count: int
    symbols: tuple[SourceSymbol, ...] = ()
    imports: tuple[SourceImport, ...] = ()
    diagnostic: SyntaxDiagnostic | None = None


class PythonSourceAnalyzer:
    def __init__(
        self,
        *,
        max_source_chars: int = 1_000_000,
        max_ast_nodes: int = 100_000,
    ) -> None:
        for value in (max_source_chars, max_ast_nodes):
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 1
            ):
                raise ValueError("Invalid analysis limit")

        self.max_source_chars = max_source_chars
        self.max_ast_nodes = max_ast_nodes

    def parse_tree(
        self,
        source: str,
        filename: str = "<source>",
    ) -> ast.Module:
        if not isinstance(source, str):
            raise TypeError("Source must be a string")

        if len(source) > self.max_source_chars:
            raise ValueError("Source exceeds analysis limit")

        try:
            tree = ast.parse(source, filename=filename)

        except RecursionError as exc:
            raise ValueError(
                "Source exceeds parser complexity limit"
            ) from exc

        for index, node in enumerate(ast.walk(tree), start=1):
            if index > self.max_ast_nodes:
                raise ValueError("AST exceeds analysis limit")

        return tree

    def analyze(
        self,
        source: str,
        filename: str = "<source>",
    ) -> SourceAnalysis:
        if not isinstance(source, str):
            raise TypeError("Source must be a string")

        if len(source) > self.max_source_chars:
            raise ValueError("Source exceeds analysis limit")

        line_count = len(source.splitlines())

        try:
            tree = self.parse_tree(source, filename)

        except SyntaxError as exc:
            return SourceAnalysis(
                filename=filename,
                success=False,
                line_count=line_count,
                diagnostic=SyntaxDiagnostic(
                    message=exc.msg,
                    line=exc.lineno,
                    column=exc.offset,
                ),
            )

        except RecursionError as exc:
            raise ValueError(
                "Source exceeds parser complexity limit"
            ) from exc

        return self.analyze_tree(
            tree, filename, line_count
        )

    def analyze_tree(
        self,
        tree: ast.Module,
        filename: str,
        line_count: int,
    ) -> SourceAnalysis:
        symbols = []
        imports = []
        stack = [(tree, ())]
        visited = 0

        while stack:
            node, scope = stack.pop()

            visited += 1

            if visited > self.max_ast_nodes:
                raise ValueError("AST exceeds analysis limit")

            child_scope = scope

            if isinstance(node, (
                ast.ClassDef,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
            )):
                if isinstance(node, ast.ClassDef):
                    kind = "class"

                elif isinstance(node, ast.AsyncFunctionDef):
                    kind = "async_function"

                else:
                    kind = "function"

                child_scope = (*scope, node.name)

                symbols.append(
                    SourceSymbol(
                        name=node.name,
                        qualified_name=".".join(child_scope),
                        kind=kind,
                        line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                    )
                )

            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(
                        SourceImport(
                            module=alias.name,
                            names=(alias.name,),
                            aliases=(alias.asname,),
                            level=0,
                            line=node.lineno,
                        )
                    )

            elif isinstance(node, ast.ImportFrom):
                imports.append(
                    SourceImport(
                        module=node.module or "",
                        names=tuple(
                            alias.name for alias in node.names
                        ),
                        aliases=tuple(
                            alias.asname for alias in node.names
                        ),
                        level=node.level,
                        line=node.lineno,
                        kind="from",
                    )
                )

            children = list(ast.iter_child_nodes(node))

            for child in reversed(children):
                stack.append((child, child_scope))

        return SourceAnalysis(
            filename=filename,
            success=True,
            line_count=line_count,
            symbols=tuple(symbols),
            imports=tuple(imports),
        )
