from development_manager.execution.testing_registry import TestRegistry
from development_manager.intelligence.code_analysis_report import CodeAnalysisReport
from development_manager.intelligence.project_structure_analysis import (
    ProjectStructureAnalyzer,
)


class TestDependencyIndex:
    def __init__(self, report, registry):
        if type(report) is not CodeAnalysisReport:
            raise TypeError("Invalid project analysis")

        if type(registry) is not TestRegistry:
            raise TypeError("Invalid test registry")

        self._graph = report.graph
        self._mapped = {}
        missing = []
        seen = set()

        test_modules = {
            module.name
            for module in report.structure.test_modules
            if (
                module.name.rsplit(".", 1)[-1].startswith("test_")
                or module.name.endswith("_test")
            )
        }

        for record in registry.records:
            normalized = ProjectStructureAnalyzer.summarize({
                "modules": {record.path: []},
            }).modules[0].name

            if normalized in seen:
                raise ValueError("Duplicate normalized test module")

            seen.add(normalized)

            if (
                normalized not in test_modules
                or normalized not in self._graph.modules
            ):
                missing.append(record.path)
                continue

            self._mapped[normalized] = record.path

        self.unmapped_files = tuple(sorted(missing))

        self.uncataloged_modules = tuple(sorted(
            test_modules - set(self._mapped)
        ))

        reasons = []

        if self.unmapped_files or self.uncataloged_modules:
            reasons.append("Incomplete test mapping")

        if self._graph.unanalyzed_modules or report.failed_modules:
            reasons.append("Incomplete source analysis")

        if self._graph.unmapped_targets:
            reasons.append("Unmapped dependency targets")

        self.full_suite_reasons = tuple(reasons)

    @property
    def mapped_count(self):
        return len(self._mapped)

    @property
    def complete(self):
        return not self.full_suite_reasons

    def test_path(self, module):
        return self._mapped.get(module)

    def direct_tests(self, module):
        return tuple(sorted(
            self._mapped[item]
            for item in self._graph.dependents(module)
            if item in self._mapped
        ))

    def transitive_tests(self, module):
        return tuple(sorted(
            self._mapped[item]
            for item in self._graph.transitive_dependents(module)
            if item in self._mapped
        ))
