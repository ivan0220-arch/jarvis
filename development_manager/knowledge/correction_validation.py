import re

from enum import StrEnum
from dataclasses import dataclass


class CorrectionCheckState(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    ERROR = "error"
    TIMEOUT = "timeout"


@dataclass(frozen=True, slots=True)
class CorrectionCheck:
    artifact_digest: str
    environment_digest: str
    check_digest: str
    report_digest: str
    state: CorrectionCheckState

    def __post_init__(self):
        for name in (
            "artifact_digest", "environment_digest",
            "check_digest", "report_digest",
        ):
            value = getattr(self, name)

            if type(value) is not str or not re.fullmatch(
                r"[a-f0-9]{64}", value
            ):
                raise ValueError(f"Invalid {name}")

        if type(self.state) is not CorrectionCheckState:
            raise ValueError("Invalid check state")


class CorrectionValidationState(StrEnum):
    READY_FOR_REVIEW = "ready_for_review"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class CorrectionValidationReport:
    correction_digest: str
    baseline: CorrectionCheck
    candidate: CorrectionCheck
    regression: CorrectionCheck
    reasons: tuple[str, ...]

    @property
    def state(self):
        return (
            CorrectionValidationState.BLOCKED
            if self.reasons
            else CorrectionValidationState.READY_FOR_REVIEW
        )

    @property
    def ready_for_review(self):
        return self.state is CorrectionValidationState.READY_FOR_REVIEW

from development_manager.knowledge.correction_proposal import CorrectionProposal


class CorrectionValidationPolicy:

    @staticmethod
    def evaluate(proposal, baseline, candidate, regression):
        if type(proposal) is not CorrectionProposal:
            raise TypeError("Invalid correction proposal")

        if any(
            type(item) is not CorrectionCheck
            for item in (baseline, candidate, regression)
        ):
            raise TypeError("Invalid correction check")

        reasons = []

        if baseline.artifact_digest != proposal.baseline_digest:
            reasons.append("Baseline identity mismatch")

        if any(
            item.artifact_digest != proposal.candidate_digest
            for item in (candidate, regression)
        ):
            reasons.append("Candidate identity mismatch")

        if len({
            item.environment_digest
            for item in (baseline, candidate, regression)
        }) != 1:
            reasons.append("Environment mismatch")

        if baseline.check_digest != candidate.check_digest:
            reasons.append("Reproduction check mismatch")

        if baseline.state is not CorrectionCheckState.FAILED:
            reasons.append("Original failure not reproduced")

        if candidate.state is not CorrectionCheckState.PASSED:
            reasons.append("Correction check failed")

        if regression.state is not CorrectionCheckState.PASSED:
            reasons.append("Regression check failed")

        return CorrectionValidationReport(
            proposal.digest,
            baseline,
            candidate,
            regression,
            tuple(reasons),
        )
