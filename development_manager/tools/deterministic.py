from __future__ import annotations

import ast
from pathlib import Path

from development_manager.core.tool import Tool, ToolRequest, ToolResult


# ============================================================
# РАЗДЕЛ 1. Базовые инструменты (не зависят от проекта)
# ============================================================

class EchoTool(Tool):
    """Возвращает аргументы как есть. Полезно для отладки."""

    name = "echo"

    async def run(self, request: ToolRequest) -> ToolResult:
        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "arguments": request.arguments,
                "context_keys": list(request.context.keys()),
            },
        )


class PythonSyntaxCheckTool(Tool):
    """Проверяет синтаксис .py-файла через ast.parse."""

    name = "python_syntax_check"

    async def run(self, request: ToolRequest) -> ToolResult:
        path = request.arguments.get("path")
        if not path:
            return ToolResult(
                tool=self.name,
                success=False,
                error="argument 'path' is required",
            )

        file = Path(path)
        if not file.is_file():
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"file not found: {path}",
            )

        try:
            source = file.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            try:
                source = file.read_text(encoding="cp1251")
            except UnicodeDecodeError:
                return ToolResult(
                    tool=self.name,
                    success=False,
                    error=f"cannot decode file: {path}",
                )

        try:
            ast.parse(source)
        except SyntaxError as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"SyntaxError: {exc.msg} (line {exc.lineno})",
            )

        return ToolResult(
            tool=self.name,
            success=True,
            output={"path": str(file), "valid": True},
        )


# ============================================================
# РАЗДЕЛ 2. Инструменты проекта (сканирование, карта, граф)
# ============================================================

class ProjectScanTool(Tool):
    """Сканирует .py-файлы и возвращает карту импортов."""

    name = "project_scan"

    async def run(self, request: ToolRequest) -> ToolResult:
        root = Path(request.arguments.get("root", "."))
        if not root.is_dir():
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"directory not found: {root}",
            )

        modules: dict[str, list[str]] = {}

        for path in root.rglob("*.py"):
            if any(
                part in {".venv", "venv", "__pycache__", ".git"}
                for part in path.parts
            ):
                continue

            rel = str(path.relative_to(root))
            imports: list[str] = []

            try:
                source = path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError:
                try:
                    source = path.read_text(encoding="cp1251")
                except UnicodeDecodeError:
                    modules[rel] = ["<encoding error>"]
                    continue

            try:
                tree = ast.parse(source)
            except SyntaxError as exc:
                modules[rel] = [f"<syntax error: {exc.msg}>"]
                continue

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append(alias.name)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.append(node.module)

            modules[rel] = imports

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "root": str(root),
                "module_count": len(modules),
                "modules": modules,
            },
        )


class DependencyGraphTool(Tool):
    """Строит обратный граф: кто зависит от указанного модуля."""

    name = "dependency_graph"

    async def run(self, request: ToolRequest) -> ToolResult:
        root = Path(request.arguments.get("root", "."))
        changed = request.arguments.get("changed")

        if not changed:
            return ToolResult(
                tool=self.name,
                success=False,
                error="argument 'changed' is required",
            )

        scan = await ProjectScanTool().run(
            ToolRequest(name="project_scan",
                        arguments={"root": str(root)})
        )

        if not scan.success:
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"scan failed: {scan.error}",
            )

        modules: dict[str, list[str]] = scan.output["modules"]
        changed_base = str(changed).replace("/", ".").removesuffix(".py")

        affected: list[str] = []
        for mod, imports in modules.items():
            for imp in imports:
                if imp == changed_base or imp.startswith(changed_base + "."):
                    affected.append(mod)
                    break

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "changed": changed,
                "affected_count": len(affected),
                "affected": affected,
            },
        )


# ============================================================
# Регистрация всех инструментов
# ============================================================

def register_all_tools(registry) -> None:
    """Регистрирует все детерминированные tools."""
    registry.register(EchoTool())
    registry.register(PythonSyntaxCheckTool())
    registry.register(ProjectScanTool())
    registry.register(DependencyGraphTool())