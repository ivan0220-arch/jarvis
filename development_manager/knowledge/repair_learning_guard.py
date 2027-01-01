import hashlib

from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.code_change_proposal import (
    CodeChangeProposal, ChangeOperation,
)
from development_manager.execution.testing_source_snapshot import TestSourceSnapshot

from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.learning_activity import LearningActivityJournal
from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.knowledge.correction_regression import (
    CorrectionRegressionAdapter,
)
from development_manager.knowledge.experience_record import ExperienceError


class RepairLearningGuard:

    def __init__(self, suite, registry, activity):
        if type(suite) is not LinuxPytestSuite:
            raise TypeError("Invalid trusted suite")

        if type(registry) is not ErrorRegistry:
            raise TypeError("Invalid error registry")

        if type(activity) is not LearningActivityJournal:
            raise TypeError("Invalid learning journal")

        self._suite = suite
        self._registry = registry
        self._activity = activity

    @property
    def suite(self):
        return self._suite

    def assess(self, proposal, *, baseline_revision, error_id):
        if type(proposal) is not CodeChangeProposal:
            raise TypeError("Invalid proposal")

        if baseline_revision != self._suite.revision:
            raise ExperienceError("Baseline revision mismatch")

        error = self._registry.get(error_id)

        if (
            error is None
            or error.task_id != proposal.task_id
            or error.domain.lower() != "software"
        ):
            raise ExperienceError("Invalid repair error binding")

        baseline, trusted = self._suite.learning_context()
        files = dict(baseline.files)

        for change in proposal.changes:
            if (
                change.path in trusted
                or CorrectionRegressionAdapter._protected(change.path)
            ):
                raise ExperienceError("Protected repair target")

            previous = files.get(change.path)
            content = change.content.encode("utf-8")

            if hashlib.sha256(content).hexdigest() != change.content_sha256:
                raise ExperienceError("Candidate content mismatch")

            if change.operation is ChangeOperation.CREATE:
                if previous is not None or change.base_sha256 is not None:
                    raise ExperienceError("Invalid file creation")

            elif change.operation is ChangeOperation.MODIFY:
                if (
                    previous is None
                    or hashlib.sha256(previous).hexdigest()
                    != change.base_sha256
                ):
                    raise ExperienceError("Original content mismatch")

            else:
                raise ExperienceError("Unsupported change operation")

            files[change.path] = content

        candidate = TestSourceSnapshot(files)

        return self._activity.assess(
            error,
            baseline=Artifact.encode(baseline),
            candidate=Artifact.encode(candidate),
        )
