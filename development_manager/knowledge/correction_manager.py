import hashlib

from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.root_cause_store import RootCauseStore
from development_manager.knowledge.root_cause_review import RootCauseDecision
from development_manager.knowledge.correction_proposal import (
    CorrectionProposal, CorrectionError,
)


class CorrectionManager:
    MAX_ARTIFACT_BYTES = 8 * 1024 * 1024

    def __init__(self, registry, causes):
        if type(registry) is not ErrorRegistry:
            raise TypeError("Invalid error registry")

        if type(causes) is not RootCauseStore:
            raise TypeError("Invalid root cause store")

        self._registry = registry
        self._causes = causes

    @classmethod
    def _hash(cls, content):
        if type(content) is not bytes or not 1 <= len(content) <= cls.MAX_ARTIFACT_BYTES:
            raise CorrectionError("Invalid artifact content")

        return hashlib.sha256(content).hexdigest()

    def _accepted_review(self, error_id, hypothesis_id):
        if self._registry.get(error_id) is None:
            raise CorrectionError("Unknown error")

        cause = self._causes.get(hypothesis_id)

        if (
            cause is None
            or cause.hypothesis.error_id != error_id
            or cause.review.decision is not RootCauseDecision.ACCEPTED
        ):
            raise CorrectionError("Root cause not accepted")

        return cause.review

    def create(self, error_id, hypothesis_id, *,
               baseline, candidate, description, expected_result):
        review = self._accepted_review(error_id, hypothesis_id)

        return CorrectionProposal(
            error_id=error_id,
            hypothesis_id=hypothesis_id,
            review_digest=review.review_digest,
            baseline_digest=self._hash(baseline),
            candidate_digest=self._hash(candidate),
            description=description,
            expected_result=expected_result,
        )

    def validate(self, proposal, *, baseline, candidate):
        if type(proposal) is not CorrectionProposal:
            raise TypeError("Invalid correction proposal")

        review = self._accepted_review(
            proposal.error_id, proposal.hypothesis_id
        )

        if (
            review.review_digest != proposal.review_digest
            or self._hash(baseline) != proposal.baseline_digest
            or self._hash(candidate) != proposal.candidate_digest
        ):
            raise CorrectionError("Correction identity mismatch")

        return True
