import hashlib

from development_manager.execution.testing_quality_gate import QualityGate
from development_manager.execution.testing_report import TestReportBuilder
from development_manager.execution.testing_selector import TestSelectionPlan
from development_manager.execution.testing_schedule_store import ScheduleState

from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.knowledge.correction_validation import (
    CorrectionCheck, CorrectionCheckState,
)


class CorrectionRegressionAdapter:

    @staticmethod
    def _protected(path):
        parts = path.casefold().split("/")
        name = parts[-1]

        return (
            "tests" in parts
            or "test" in parts
            or name.startswith("test_")
            or name.endswith("_test.py")
            or name in {
                "conftest.py", "pytest.ini", "pyproject.toml",
                "setup.cfg", "tox.ini",
            }
        )

    @classmethod
    def verify_test_integrity(cls, baseline, candidate, registry):
        old = dict(baseline.files)
        new = dict(candidate.files)

        protected = {
            path for path in old.keys() | new.keys()
            if cls._protected(path)
        }

        for record in registry.records:
            protected.add(record.path)

            content = old.get(record.path)

            if (
                type(content) is not bytes
                or hashlib.sha256(content).hexdigest() != record.sha256
            ):
                raise CorrectionError("Trusted test registry mismatch")

        for path in protected:
            if old.get(path) != new.get(path):
                raise CorrectionError("Protected test material changed")

        return True

    @classmethod
    def evaluate(cls, proposal, baseline, candidate, plan, store, *,
                 registry, profiles, catalog, impact,
                 available_platforms, environment_digest):

        Artifact.validate_pair(proposal, baseline, candidate)

        cls.verify_test_integrity(
            baseline, candidate, registry
        )

        if type(plan) is not TestSelectionPlan or plan.full_suite is not True:
            raise CorrectionError("Full regression required")

        gate = QualityGate.evaluate_tests(
            plan, store, candidate,
            registry=registry,
            profiles=profiles,
            catalog=catalog,
            impact=impact,
            available_platforms=available_platforms,
            expected_source_digest=candidate.digest,
        )

        if not gate.successful or not gate.fault_verified:
            raise CorrectionError("Regression quality gate blocked")

        report = TestReportBuilder.build(store, candidate)

        if (
            not report.approved
            or report.source_digest != candidate.digest
            or report.plan_digest != plan.digest
            or report.execution_digest != gate.execution_digest
            or report.total_cases != plan.case_count
            or not report.files
            or any(
                item.state is not ScheduleState.PASSED
                for item in report.files
            )
        ):
            raise CorrectionError("Regression evidence mismatch")

        return CorrectionCheck(
            artifact_digest=proposal.candidate_digest,
            environment_digest=environment_digest,
            check_digest=plan.digest,
            report_digest=report.digest,
            state=CorrectionCheckState.PASSED,
        )
