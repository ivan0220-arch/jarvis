import hashlib
import json

from dataclasses import asdict

from development_manager.execution.testing_report import TestReportBuilder
from development_manager.execution.testing_diagnostics import DiagnosticsManager
from development_manager.execution.testing_schedule_store import ScheduleState
from development_manager.execution.sandbox_diagnostics import trusted_test_ids

from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.knowledge.correction_validation import (
    CorrectionCheck, CorrectionCheckState,
)


class CorrectionReproductionAdapter:

    @staticmethod
    def evaluate(proposal, baseline_store, baseline, candidate_store,
                 candidate, *, expected_node_id, environment_digest,
                 candidate_failed=False):

        if type(candidate_failed) is not bool:
            raise TypeError("Invalid candidate state option")

        expected_state = (
            ScheduleState.FAILED if candidate_failed
            else ScheduleState.PASSED
        )

        Artifact.validate_pair(proposal, baseline, candidate)

        original = TestReportBuilder.build(baseline_store, baseline)
        corrected = TestReportBuilder.build(candidate_store, candidate)

        if not original.approved or not corrected.approved:
            raise CorrectionError("Execution not approved")

        first = baseline_store.schedule.tasks
        second = candidate_store.schedule.tasks

        if len(first) != 1 or first != second:
            raise CorrectionError("Reproduction selection mismatch")

        task = first[0]

        if (
            type(expected_node_id) is not str
            or task.node_ids != (expected_node_id,)
            or "[" in expected_node_id
            or not expected_node_id.startswith(task.path + "::")
        ):
            raise CorrectionError("Invalid reproduction test")

        old_test = dict(baseline.files).get(task.path)
        new_test = dict(candidate.files).get(task.path)

        if old_test is None or old_test != new_test:
            raise CorrectionError("Trusted reproduction test changed")

        module = task.path.removesuffix(".py").replace("/", ".")
        name = expected_node_id.split("::", 1)[1]
        test_id = module + "." + name.replace("::", ".")

        if test_id not in trusted_test_ids(
            dict(baseline.files), (task.path,)
        ):
            raise CorrectionError("Unknown reproduction test")

        if (
            len(original.files) != 1
            or original.files[0].state is not ScheduleState.FAILED
            or len(corrected.files) != 1
            or corrected.files[0].state is not expected_state
            or (not candidate_failed and corrected.files[0].diagnostics)
        ):
            raise CorrectionError("Reproduction check not satisfied")

        diagnosis = DiagnosticsManager.evaluate(
            baseline_store, baseline
        )

        if diagnosis.execution_digest != original.execution_digest:
            raise CorrectionError("Diagnostic identity mismatch")

        if len(diagnosis.diagnostics) != 1:
            raise CorrectionError("Unexpected diagnostic count")

        diagnostic = diagnosis.diagnostics[0]

        if (
            diagnostic.confirmed_failure_ids != (test_id,)
            or diagnostic.confirmed_error_ids
            or len(original.files[0].diagnostics) != 1
        ):
            raise CorrectionError("Original defect not confirmed")

        if candidate_failed:
            failure = DiagnosticsManager.evaluate(
                candidate_store, candidate
            )

            if (
                failure.execution_digest != corrected.execution_digest
                or len(failure.diagnostics) != 1
                or failure.diagnostics[0].confirmed_failure_ids != (test_id,)
                or failure.diagnostics[0].confirmed_error_ids
                or len(corrected.files[0].diagnostics) != 1
            ):
                raise CorrectionError("Candidate failure not confirmed")

        check_digest = hashlib.sha256(json.dumps(
            {"version": 1, "task": asdict(task)},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()

        return (
            CorrectionCheck(
                proposal.baseline_digest,
                environment_digest,
                check_digest,
                original.digest,
                CorrectionCheckState.FAILED,
            ),
            CorrectionCheck(
                proposal.candidate_digest,
                environment_digest,
                check_digest,
                corrected.digest,
                CorrectionCheckState.FAILED if candidate_failed
                else CorrectionCheckState.PASSED,
            ),
        )
