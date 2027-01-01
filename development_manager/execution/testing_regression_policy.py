from development_manager.execution.testing_registry import TestRegistry
from development_manager.execution.testing_catalog import CollectedTestCatalog
from development_manager.execution.testing_impact import TestingImpactReport
from development_manager.execution.testing_selector import TestSelectionPlan


class RegressionPolicyError(ValueError):
    pass


class RegressionPolicy:

    @staticmethod
    def validate(plan, impact, registry, catalog, *, force_full=False):
        if (
            type(plan) is not TestSelectionPlan
            or type(impact) is not TestingImpactReport
            or type(registry) is not TestRegistry
            or type(catalog) is not CollectedTestCatalog
            or type(force_full) is not bool
        ):
            raise RegressionPolicyError("Invalid regression context")

        if (
            not plan.ready
            or not impact.catalog_complete
            or plan.registry_digest != registry.digest
            or impact.registry_digest != registry.digest
            or catalog.registry_digest != registry.digest
            or plan.catalog_digest != catalog.digest
        ):
            raise RegressionPolicyError("Regression identity mismatch")

        full_required = (
            impact.requires_full_suite or force_full
        )

        if full_required and not plan.full_suite:
            raise RegressionPolicyError("Full regression required")

        registered = {
            item.path: item for item in registry.records
        }

        required = (
            set(registered)
            if plan.full_suite
            else set(impact.required_files)
        )

        selected = {
            item.path: item for item in plan.files
        }

        if (
            not required
            or len(selected) != len(plan.files)
            or set(selected) != required
            or not required.issubset(registered)
        ):
            raise RegressionPolicyError("Incomplete test coverage")

        for path, task in selected.items():
            cases = catalog.for_file(path)

            if (
                task.sha256 != registered[path].sha256
                or not cases
                or tuple(sorted(task.node_ids))
                != tuple(sorted(case.node_id for case in cases))
            ):
                raise RegressionPolicyError("Test case coverage mismatch")

        return True
