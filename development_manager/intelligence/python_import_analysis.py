from __future__ import annotations

import sys

from dataclasses import dataclass
from enum import StrEnum

from development_manager.intelligence.python_source_analysis import (
    SourceAnalysis,
)

from development_manager.intelligence.project_structure_analysis import (
    ProjectStructure,
)


class ImportKind(StrEnum):
    INTERNAL = "internal"
    STDLIB = "stdlib"
    EXTERNAL = "external"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class ResolvedImport:
    requested: str
    kind: ImportKind
    target: str | None
    line: int
    alias: str | None = None


class PythonImportAnalyzer:
    def __init__(
        self,
        structure: ProjectStructure,
    ) -> None:
        self._structure = structure

        self._modules = {
            module.name
            for module in structure.modules
        }

        self._local_roots = {
            name.split(".")[0]
            for name in self._modules
        }

        self._namespaces = set()

        for name in self._modules:
            parts = name.split(".")

            for index in range(1, len(parts)):
                self._namespaces.add(
                    ".".join(parts[:index])
                )

    def _local_target(self, name):
        package_init = name + ".__init__"

        if package_init in self._modules:
            return package_init

        if name in self._modules:
            return name

        if name in self._namespaces:
            return name

        return None

    def _classify(self, name, relative=False):
        target = self._local_target(name)

        if target is not None:
            return ImportKind.INTERNAL, target

        root = name.split(".")[0]

        if relative or root in self._local_roots:
            return ImportKind.UNRESOLVED, None

        if root in sys.stdlib_module_names:
            return ImportKind.STDLIB, name

        return ImportKind.EXTERNAL, name

    def analyze(
        self,
        module_name: str,
        source: SourceAnalysis,
    ) -> tuple[ResolvedImport, ...]:
        if not source.success:
            raise ValueError(
                "Cannot analyze invalid Python source"
            )

        module = self._structure.get_module(module_name)

        results = []

        for record in source.imports:
            base = record.module

            if record.level:
                package = (
                    module.package.split(".")
                    if module.package
                    else []
                )

                if record.level > len(package):
                    for name, alias in zip(
                        record.names,
                        record.aliases,
                    ):
                        results.append(
                            ResolvedImport(
                                requested=(
                                    "." * record.level
                                    + record.module
                                    + ("." if record.module else "")
                                    + name
                                ),
                                kind=ImportKind.UNRESOLVED,
                                target=None,
                                line=record.line,
                                alias=alias,
                            )
                        )

                    continue

                keep = len(package) - record.level + 1
                parts = package[:keep]

                if base:
                    parts.append(base)

                base = ".".join(parts)

            if record.kind == "from":
                for name, alias in zip(
                    record.names,
                    record.aliases,
                ):
                    requested = f"{base}.{name}"

                    target = (
                        self._local_target(requested)
                        if name != "*"
                        else None
                    )

                    if target is not None:
                        kind = ImportKind.INTERNAL

                    else:
                        kind, target = self._classify(
                            base,
                            relative=record.level > 0,
                        )

                    results.append(
                        ResolvedImport(
                            requested=requested,
                            kind=kind,
                            target=target,
                            line=record.line,
                            alias=alias,
                        )
                    )

            else:
                kind, target = self._classify(base)

                results.append(
                    ResolvedImport(
                        requested=base,
                        kind=kind,
                        target=target,
                        line=record.line,
                        alias=record.aliases[0],
                    )
                )

        return tuple(results)
