from __future__ import annotations

from dataclasses import dataclass

from development_manager.core.tool import (
    ToolRegistry,
    ToolRequest,
)


class ProjectStructureError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ProjectModule:
    name: str
    package: str
    imports: tuple[str, ...]
    is_test: bool
    is_package: bool


@dataclass(frozen=True, slots=True)
class ProjectStructure:
    modules: tuple[ProjectModule, ...]
    packages: tuple[str, ...]

    @property
    def module_count(self) -> int:
        return len(self.modules)

    @property
    def test_modules(self) -> tuple[ProjectModule, ...]:
        return tuple(
            module for module in self.modules
            if module.is_test
        )

    @property
    def source_modules(self) -> tuple[ProjectModule, ...]:
        return tuple(
            module for module in self.modules
            if not module.is_test
        )

    def get_module(self, name: str) -> ProjectModule:
        for module in self.modules:
            if module.name == name:
                return module

        raise ProjectStructureError(
            f"Module not found: {name}"
        )


class ProjectStructureAnalyzer:
    def __init__(
        self,
        tools: ToolRegistry,
    ) -> None:
        self._tools = tools

    async def analyze(
        self,
        root: str = ".",
    ) -> ProjectStructure:
        result = await self._tools.execute(
            ToolRequest(
                name="project_scan",
                arguments={"root": root},
            )
        )

        if not result.success:
            raise ProjectStructureError(
                "Project scan failed"
            )

        return self.summarize(result.output)

    @staticmethod
    def summarize(output) -> ProjectStructure:
        if not isinstance(output, dict):
            raise ProjectStructureError(
                "Invalid project scan result"
            )

        raw_modules = output.get("modules")

        if not isinstance(raw_modules, dict):
            raise ProjectStructureError(
                "Invalid module collection"
            )

        modules = []
        packages = set()
        seen = set()

        for name, imports in raw_modules.items():
            if not isinstance(name, str) or not name.strip():
                raise ProjectStructureError(
                    "Invalid module name"
                )

            if not isinstance(imports, (list, tuple)):
                raise ProjectStructureError(
                    f"Invalid imports for module: {name}"
                )

            if any(
                not isinstance(item, str)
                for item in imports
            ):
                raise ProjectStructureError(
                    f"Invalid import name in module: {name}"
                )

            normalized = name.replace(chr(92), "/")

            if normalized.startswith("./"):
                normalized = normalized[2:]

            path_parts = normalized.split("/")

            if any(
                part in {"", ".", ".."} or ":" in part
                for part in path_parts
            ):
                raise ProjectStructureError(
                    f"Invalid module path: {name}"
                )

            normalized = normalized.removesuffix(".py")
            name = normalized.replace("/", ".")

            if not name or any(
                not part for part in name.split(".")
            ):
                raise ProjectStructureError(
                    "Invalid normalized module name"
                )

            if name in seen:
                raise ProjectStructureError(
                    f"Duplicate module: {name}"
                )

            seen.add(name)

            parts = name.split(".")
            leaf = parts[-1]
            package = ".".join(parts[:-1])

            is_package = leaf == "__init__"

            is_test = (
                any(
                    part in {"tests", "test"}
                    for part in parts[:-1]
                )
                or leaf.startswith("test_")
                or leaf.endswith("_test")
                or leaf == "conftest"
            )

            if is_package and package:
                packages.add(package)

            modules.append(
                ProjectModule(
                    name=name,
                    package=package,
                    imports=tuple(sorted(set(imports))),
                    is_test=is_test,
                    is_package=is_package,
                )
            )

        return ProjectStructure(
            modules=tuple(sorted(
                modules,
                key=lambda module: module.name,
            )),
            packages=tuple(sorted(packages)),
        )
