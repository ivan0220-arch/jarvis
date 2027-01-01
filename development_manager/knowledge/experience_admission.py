import hashlib
import json

from dataclasses import dataclass, asdict

from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.correction_store import CorrectionStore
from development_manager.knowledge.failure_fingerprint import FailureFingerprint
from development_manager.knowledge.correction_validation_service import (
    CorrectionValidationService,
)
from development_manager.knowledge.experience_record import (
    ExperienceRecord, ExperienceOutcome, ExperienceError,
)


def digest_of(data):
    return hashlib.sha256(json.dumps(
        data, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ExperienceAdmissionPlan:
    error_id: str
    correction_id: str
    correction_digest: str
    family_digest: str
    exact_digest: str
    validation_digest: str
    outcome: ExperienceOutcome

    @property
    def digest(self):
        return digest_of({
            "version": 1,
            "purpose": "experience_admission",
            **asdict(self),
        })


class ExperienceAdmission:

    def __init__(self, registry, corrections, *, owner_authorizer):
        if type(registry) is not ErrorRegistry:
            raise TypeError("Invalid error registry")

        if type(corrections) is not CorrectionStore:
            raise TypeError("Invalid correction store")

        if not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        self._registry = registry
        self._corrections = corrections
        self._validator = CorrectionValidationService(corrections)
        self._authorize = owner_authorizer

    def prepare(self, correction_id, **validation_context):
        proposal = self._corrections.get(correction_id)

        if proposal is None:
            raise ExperienceError("Unknown correction")

        error = self._registry.get(proposal.error_id)

        if error is None:
            raise ExperienceError("Unknown error")

        report = self._validator.evaluate(
            correction_id, **validation_context
        )

        if (
            not report.ready_for_review
            or report.correction_digest != proposal.digest
        ):
            raise ExperienceError("Correction validation mismatch")

        fingerprint = FailureFingerprint.build(error)

        return ExperienceAdmissionPlan(
            error_id=error.error_id,
            correction_id=proposal.correction_id,
            correction_digest=proposal.digest,
            family_digest=fingerprint.family_digest,
            exact_digest=fingerprint.exact_digest,
            validation_digest=digest_of(asdict(report)),
            outcome=ExperienceOutcome.APPROVED_CORRECTION,
        )

    def admit(self, correction_id, expected_digest, *,
              owner_context, failed_attempt=False, **validation_context):

        try:
            authorized = self._authorize(owner_context) is True
        except Exception:
            authorized = False

        if not authorized:
            raise PermissionError("Owner authorization required")

        if type(failed_attempt) is not bool:
            raise TypeError("Invalid experience mode")

        prepare = (
            self.prepare_failed if failed_attempt
            else self.prepare
        )

        plan = prepare(correction_id, **validation_context)

        if type(expected_digest) is not str or plan.digest != expected_digest:
            raise ExperienceError("Experience admission mismatch")

        return ExperienceRecord(
            **asdict(plan),
            owner_review_digest=plan.digest,
        )

    def prepare_failed(self, correction_id, *,
                       baseline_store, baseline,
                       candidate_store, candidate,
                       expected_node_id, environment_digest):

        from development_manager.knowledge.correction_reproduction import (
            CorrectionReproductionAdapter,
        )

        proposal = self._corrections.get(correction_id)

        if proposal is None:
            raise ExperienceError("Unknown correction")

        error = self._registry.get(proposal.error_id)

        if error is None:
            raise ExperienceError("Unknown error")

        original, failed = CorrectionReproductionAdapter.evaluate(
            proposal, baseline_store, baseline,
            candidate_store, candidate,
            expected_node_id=expected_node_id,
            environment_digest=environment_digest,
            candidate_failed=True,
        )

        fingerprint = FailureFingerprint.build(error)

        validation_digest = digest_of({
            "version": 1,
            "purpose": "failed_attempt",
            "baseline": asdict(original),
            "candidate": asdict(failed),
        })

        return ExperienceAdmissionPlan(
            error_id=error.error_id,
            correction_id=proposal.correction_id,
            correction_digest=proposal.digest,
            family_digest=fingerprint.family_digest,
            exact_digest=fingerprint.exact_digest,
            validation_digest=validation_digest,
            outcome=ExperienceOutcome.FAILED_ATTEMPT,
        )
