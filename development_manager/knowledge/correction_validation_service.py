from development_manager.knowledge.correction_store import CorrectionStore
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.knowledge.correction_reproduction import (
    CorrectionReproductionAdapter,
)
from development_manager.knowledge.correction_regression import (
    CorrectionRegressionAdapter,
)
from development_manager.knowledge.correction_validation import (
    CorrectionValidationPolicy,
)


class CorrectionValidationService:

    def __init__(self, corrections):
        if type(corrections) is not CorrectionStore:
            raise TypeError("Invalid correction store")

        self._corrections = corrections

    def evaluate(self, correction_id, *,
                 baseline_store, baseline,
                 candidate_store, candidate,
                 regression_store, regression_plan,
                 registry, profiles, catalog, impact,
                 available_platforms, expected_node_id,
                 environment_digest):

        proposal = self._corrections.get(correction_id)

        if proposal is None:
            raise CorrectionError("Unknown correction")

        original, corrected = CorrectionReproductionAdapter.evaluate(
            proposal, baseline_store, baseline,
            candidate_store, candidate,
            expected_node_id=expected_node_id,
            environment_digest=environment_digest,
        )

        target = baseline_store.schedule.tasks[0]

        if not any(
            task.path == target.path
            and task.sha256 == target.sha256
            and task.platform == target.platform
            and expected_node_id in task.node_ids
            for task in regression_plan.files
        ):
            raise CorrectionError("Reproduction test missing from regression")

        regression = CorrectionRegressionAdapter.evaluate(
            proposal, baseline, candidate,
            regression_plan, regression_store,
            registry=registry,
            profiles=profiles,
            catalog=catalog,
            impact=impact,
            available_platforms=available_platforms,
            environment_digest=environment_digest,
        )

        report = CorrectionValidationPolicy.evaluate(
            proposal, original, corrected, regression
        )

        if not report.ready_for_review:
            raise CorrectionError("Correction validation blocked")

        return report
