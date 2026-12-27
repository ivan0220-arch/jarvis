from __future__ import annotations

import ast
import os
from pathlib import Path

from development_manager.core.tool import Tool, ToolRequest, ToolResult
from development_manager.security.path_policy import FileAccessPolicy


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


MAX_PYTHON_SOURCE_BYTES = 2 * 1024 * 1024
MAX_SCAN_TOTAL_BYTES = 32 * 1024 * 1024
MAX_SCAN_IMPORTS = 20000


def _read_python_bytes(
    file: Path,
    remaining_bytes: int | None = None,
) -> bytes:
    limit = MAX_PYTHON_SOURCE_BYTES

    if remaining_bytes is not None:
        limit = min(limit, remaining_bytes)

    with file.open("rb") as stream:
        raw = stream.read(limit + 1)

    if len(raw) > MAX_PYTHON_SOURCE_BYTES:
        raise ValueError("Python file size exceeds allowed limit")

    if remaining_bytes is not None and len(raw) > remaining_bytes:
        raise ValueError("Scan total bytes limit exceeded")

    return raw


def _read_python_source(file: Path) -> str:
    return _decode_python_source(_read_python_bytes(file))


def _decode_python_source(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1251")
        except UnicodeDecodeError:
            raise ValueError("Cannot decode Python source file") from None


class PythonSyntaxCheckTool(Tool):
    """Check Python syntax inside an allowed workspace."""

    name = "python_syntax_check"

    def __init__(
        self,
        policy: FileAccessPolicy | None = None,
    ) -> None:
        self.policy = (
            policy if policy is not None
            else FileAccessPolicy(Path.cwd())
        )

    async def run(self, request: ToolRequest) -> ToolResult:
        path = request.arguments.get("path")

        def failure(error: str) -> ToolResult:
            return ToolResult(
                tool=self.name,
                success=False,
                error=error,
            )

        if not path:
            return failure("argument 'path' is required")

        try:
            file = self.policy.resolve_read_path(path)

            if not file.is_file():
                return failure("Path is not a file")

            if file.suffix.casefold() != ".py":
                return failure("Only Python .py files are allowed")

            source = _read_python_source(file)

        except FileNotFoundError:
            return failure(f"file not found: {path}")

        except (ValueError, OSError) as exc:
            return failure(str(exc))

        try:
            ast.parse(source)

        except SyntaxError as exc:
            return failure(
                f"SyntaxError: {exc.msg} (line {exc.lineno})"
            )

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "path": str(Path(path)),
                "valid": True,
            },
        )


# ============================================================
# РАЗДЕЛ 2. Инструменты проекта (сканирование, карта, граф)
# ============================================================

class ProjectScanTool(Tool):
    """Scan Python imports inside a bounded workspace."""

    name = "project_scan"

    def __init__(
        self,
        policy: FileAccessPolicy | None = None,
        *,
        max_files: int = 2000,
        max_entries: int = 20000,
        max_depth: int = 20,
        max_total_bytes: int = MAX_SCAN_TOTAL_BYTES,
        max_imports: int = MAX_SCAN_IMPORTS,
        source_only: bool = False,
    ) -> None:
        for name, value, minimum in (
            ("max_files", max_files, 1),
            ("max_entries", max_entries, 1),
            ("max_depth", max_depth, 0),
            ("max_total_bytes", max_total_bytes, 1),
            ("max_imports", max_imports, 1),
        ):
            if type(value) is not int or value < minimum:
                raise ValueError(f"Invalid {name}")

        self.policy = (
            policy if policy is not None
            else FileAccessPolicy(Path.cwd())
        )

        self.max_files = max_files
        self.max_entries = max_entries
        self.max_depth = max_depth
        self.max_total_bytes = max_total_bytes
        self.max_imports = max_imports
        self._source_only = source_only

    async def run(self, request: ToolRequest) -> ToolResult:
        return self._scan(request)

    def _scan(self, request: ToolRequest) -> ToolResult:
        raw_root = request.arguments.get("root", ".")

        def failure(error: str) -> ToolResult:
            return ToolResult(
                tool=self.name,
                success=False,
                error=error,
            )

        try:
            root = self.policy.resolve_read_path(raw_root)

            if not root.is_dir():
                return failure("Scan root is not a directory")

        except (ValueError, OSError) as exc:
            return failure(str(exc))

        modules: dict[str, list[str]] = {}
        sources: dict[str, str] = {}
        stack = [(root, 0)]
        visited_entries = 0
        total_bytes = 0
        total_imports = 0

        try:
            while stack:
                directory, depth = stack.pop()

                with os.scandir(directory) as entries:
                    for entry in entries:
                        visited_entries += 1

                        if visited_entries > self.max_entries:
                            return failure("Scan entries limit exceeded")

                        path = Path(entry.path)

                        if entry.is_symlink():
                            continue

                        if entry.is_dir(follow_symlinks=False):
                            if path.is_junction():
                                continue

                            try:
                                safe_path = self.policy.resolve_read_path(path)
                            except PermissionError:
                                continue

                            if depth >= self.max_depth:
                                return failure("Scan depth limit exceeded")

                            stack.append((safe_path, depth + 1))
                            continue

                        if path.suffix.casefold() != ".py":
                            continue

                        if not entry.is_file(follow_symlinks=False):
                            continue

                        try:
                            safe_path = self.policy.resolve_read_path(path)
                        except PermissionError:
                            continue

                        if len(modules) >= self.max_files:
                            return failure("Scan files limit exceeded")

                        rel = str(path.relative_to(root))
                        imports: list[str] = []

                        try:
                            raw = _read_python_bytes(
                                safe_path,
                                remaining_bytes=(
                                    self.max_total_bytes - total_bytes
                                ),
                            )

                            total_bytes += len(raw)
                            source = _decode_python_source(raw)
                        except ValueError as exc:
                            if str(exc) == "Cannot decode Python source file":
                                modules[rel] = ["<encoding error>"]
                                continue
                            return failure(str(exc))

                        if self._source_only:
                            sources[rel] = source
                            modules[rel] = []
                            continue

                        try:
                            tree = ast.parse(source)
                        except SyntaxError as exc:
                            modules[rel] = [f"<syntax error: {exc.msg}>"]
                            continue

                        for node in ast.walk(tree):
                            if isinstance(node, ast.Import):
                                names = (alias.name for alias in node.names)
                            elif isinstance(node, ast.ImportFrom) and node.module:
                                names = (node.module,)
                            else:
                                continue

                            for imported_name in names:
                                total_imports += 1

                                if total_imports > self.max_imports:
                                    return failure(
                                        "Scan imports limit exceeded"
                                    )

                                imports.append(imported_name)

                        modules[rel] = imports

        except (ValueError, OSError) as exc:
            return failure(str(exc))

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "root": str(Path(raw_root)),
                "module_count": len(modules),
                "modules": modules,
                **({"sources": sources} if self._source_only else {}),
            },
        )


class DependencyGraphTool(Tool):
    """Строит обратный граф: кто зависит от указанного модуля."""

    name = "dependency_graph"

    def __init__(
        self,
        policy: FileAccessPolicy | None = None,
        *,
        max_files: int = 2000,
        max_entries: int = 20000,
        max_depth: int = 20,
        max_total_bytes: int = MAX_SCAN_TOTAL_BYTES,
        max_imports: int = MAX_SCAN_IMPORTS,
    ) -> None:
        self._scanner = ProjectScanTool(
            policy=policy,
            max_files=max_files,
            max_entries=max_entries,
            max_depth=max_depth,
            max_total_bytes=max_total_bytes,
            max_imports=max_imports,
        )

    async def run(self, request: ToolRequest) -> ToolResult:
        root = request.arguments.get("root", ".")
        changed = request.arguments.get("changed")

        if not changed:
            return ToolResult(
                tool=self.name,
                success=False,
                error="argument 'changed' is required",
            )

        scan = await self._scanner.run(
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
    policy = FileAccessPolicy(Path.cwd())

    registry.register(PythonSyntaxCheckTool(policy=policy))
    registry.register(ProjectScanTool(policy=policy))
    registry.register(DependencyGraphTool(policy=policy))