from __future__ import annotations

from dataclasses import dataclass

from development_manager.intelligence.dependency_mapping import (
    DependencyGraph,
)

from development_manager.intelligence.project_structure_analysis import (
    ProjectStructure,
    ProjectStructureAnalyzer,
)


@dataclass(frozen=True, slots=True)
class ChangeImpactReport:
    changed_modules: tuple[str, ...]
    unknown_changes: tuple[str, ...]
    direct_dependents: tuple[str, ...]
    indirect_dependents: tuple[str, ...]
    affected_modules: tuple[str, ...]
    related_tests: tuple[str, ...]
    heuristic_tests: tuple[str, ...]
    full_suite_reasons: tuple[str, ...]

    @property
    def suggested_tests(self) -> tuple[str, ...]:
        return tuple(sorted(
            set(self.related_tests)
            | set(self.heuristic_tests)
        ))

    @property
    def requires_full_suite(self) -> bool:
        return bool(self.full_suite_reasons)

    @property
    def affected_count(self) -> int:
        return len(self.affected_modules)


class ChangeImpactAnalyzer:
    def __init__(
        self,
        structure: ProjectStructure,
        graph: DependencyGraph,
    ) -> None:
        self._structure = structure
        self._graph = graph

        self._modules = {
            module.name
            for module in structure.modules
        }

        if self._modules != set(graph.modules):
            raise ValueError(
                "Project structure and dependency graph mismatch"
            )

    def _normalize(self, name):
        if name in self._modules:
            return name

        result = ProjectStructureAnalyzer.summarize({
            "modules": {name: []},
        })

        return result.modules[0].name

    @staticmethod
    def _is_test_file(name):
        leaf = name.rsplit(".", 1)[-1]

        return (
            leaf.startswith("test_")
            or leaf.endswith("_test")
        )

    def analyze(
        self,
        changed_modules: tuple[str, ...],
    ) -> ChangeImpactReport:
        if (
            not isinstance(changed_modules, (tuple, list))
            or not changed_modules
        ):
            raise ValueError(
                "At least one changed module is required"
            )

        changed = set()
        unknown = set()
        reasons = set()

        for raw in changed_modules:
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("Invalid changed module")

            name = self._normalize(raw)

            if name in self._modules:
                changed.add(name)
            else:
                unknown.add(name)

        if unknown:
            reasons.add("Unknown changed modules")

        if self._graph.unanalyzed_modules:
            reasons.add("Incomplete dependency analysis")

        if self._graph.unmapped_targets:
            reasons.add("Unmapped dependency targets")

        roots = set(changed)

        for module in changed:
            if module == "__init__":
                roots.update(self._modules)

                reasons.add(
                    "Root package initializer changed"
                )

            elif module.endswith(".__init__"):
                prefix = module.removesuffix("__init__")

                roots.update(
                    name
                    for name in self._modules
                    if name.startswith(prefix)
                )

                reasons.add(
                    "Package initializer changed"
                )

            if module.rsplit(".", 1)[-1] == "conftest":
                reasons.add(
                    "Test infrastructure changed"
                )

        direct = set()

        for module in changed:
            direct.update(
                self._graph.dependents(module)
            )

        direct.difference_update(changed)

        affected = set(roots)

        for module in roots:
            affected.update(
                self._graph.transitive_dependents(module)
            )

        indirect = affected - changed - direct

        test_names = {
            module.name
            for module in self._structure.test_modules
            if self._is_test_file(module.name)
        }

        related_tests = affected & test_names

        heuristic_tests = set()

        affected_leaves = {
            name.rsplit(".", 1)[-1]
            for name in affected
            if name not in test_names
        }

        for test in test_names:
            leaf = test.rsplit(".", 1)[-1]

            if (
                leaf.startswith("test_")
                and leaf.removeprefix("test_")
                in affected_leaves
            ):
                heuristic_tests.add(test)

            elif (
                leaf.endswith("_test")
                and leaf.removesuffix("_test")
                in affected_leaves
            ):
                heuristic_tests.add(test)

        heuristic_tests.difference_update(
            related_tests
        )

        if not related_tests and not heuristic_tests:
            reasons.add("No related tests identified")

        return ChangeImpactReport(
            changed_modules=tuple(sorted(changed)),
            unknown_changes=tuple(sorted(unknown)),
            direct_dependents=tuple(sorted(direct)),
            indirect_dependents=tuple(sorted(indirect)),
            affected_modules=tuple(sorted(affected)),
            related_tests=tuple(sorted(related_tests)),
            heuristic_tests=tuple(sorted(heuristic_tests)),
            full_suite_reasons=tuple(sorted(reasons)),
        )
