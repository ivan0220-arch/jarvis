from dataclasses import dataclass

from development_manager.execution.testing_dependency_index import TestDependencyIndex
from development_manager.intelligence.change_impact_analysis import ChangeImpactAnalyzer


@dataclass(frozen=True, slots=True)
class TestingImpactReport:
    __test__ = False
    registry_digest: str
    changed_modules: tuple[str, ...]
    affected_modules: tuple[str, ...]
    related_files: tuple[str, ...]
    required_files: tuple[str, ...]
    full_suite_reasons: tuple[str, ...]
    catalog_complete: bool

    @property
    def requires_full_suite(self):
        return bool(self.full_suite_reasons)


class TestingImpactService:
    __test__ = False
    def __init__(self, analysis, registry):
        self._index = TestDependencyIndex(analysis, registry)
        self._registry = registry

        self._analyzer = ChangeImpactAnalyzer(
            analysis.structure, analysis.graph
        )

    @staticmethod
    def _critical(module):
        if module.startswith((
            "development_manager.security.",
            "development_manager.core.",
            "jarvis.gateway.api.",
        )):
            return True

        if module.startswith("development_manager.execution."):
            leaf = module.rsplit(".", 1)[-1]

            return (
                leaf.startswith((
                    "runtime_", "sandbox_", "release_", "linux_worker_",
                ))
                or leaf in {
                    "controlled_apply",
                    "change_owner_approval",
                    "change_rollback",
                    "managed_process",
                    "autonomous_repair",
                    "queued_repair_service",
                    "testing_dependency_index",
                    "testing_impact",
                    "testing_selector",
                    "testing_catalog",
                    "testing_registry",
                    "testing_profiles",
                }
            )

        return False

    def analyze(self, changed_modules):
        if (
            type(changed_modules) is not tuple
            or not 1 <= len(changed_modules) <= 128
        ):
            raise ValueError("Invalid change collection")

        impact = self._analyzer.analyze(changed_modules)

        reasons = set(impact.full_suite_reasons)
        reasons.update(self._index.full_suite_reasons)

        related = set()

        for module in impact.suggested_tests:
            path = self._index.test_path(module)

            if path is None:
                reasons.add("Unmapped related test")
            else:
                related.add(path)

        if any(self._critical(module) for module in impact.changed_modules):
            reasons.add("Critical component changed")
        elif any(
            self._critical(module)
            for module in impact.affected_modules
        ):
            reasons.add("Critical dependent affected")

        if not related:
            reasons.add("Targeted tests unavailable")

        if reasons:
            required = tuple(record.path for record in self._registry.records)
        else:
            required = tuple(sorted(related))

        return TestingImpactReport(
            registry_digest=self._registry.digest,
            changed_modules=impact.changed_modules,
            affected_modules=impact.affected_modules,
            related_files=tuple(sorted(related)),
            required_files=required,
            full_suite_reasons=tuple(sorted(reasons)),
            catalog_complete=not (
                self._index.unmapped_files
                or self._index.uncataloged_modules
            ),
        )
