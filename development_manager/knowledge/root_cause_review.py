import hashlib
import json

from enum import StrEnum
from dataclasses import dataclass

from development_manager.knowledge.root_cause import (
    RootCauseHypothesis, RootCauseError,
)
from development_manager.knowledge.root_cause_evidence import RootCauseEvidence
from development_manager.knowledge.error_registry import ErrorRegistry


class RootCauseDecision(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class RootCauseReview:
    error_id: str
    hypothesis_id: str
    review_digest: str
    decision: RootCauseDecision


class RootCauseReviewer:

    def __init__(self, registry, *, owner_authorizer):
        if type(registry) is not ErrorRegistry:
            raise TypeError("Invalid error registry")

        if not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        self._registry = registry
        self._authorize = owner_authorizer

    def prepare(self, hypothesis, materials):
        if type(hypothesis) is not RootCauseHypothesis:
            raise RootCauseError("Invalid hypothesis")

        if self._registry.get(hypothesis.error_id) is None:
            raise RootCauseError("Unknown error")

        if type(materials) is not tuple or not 1 <= len(materials) <= 32:
            raise RootCauseError("Invalid evidence bundle")

        digests = set()

        for item in materials:
            if type(item) is not tuple or len(item) != 2:
                raise RootCauseError("Invalid evidence item")

            evidence, content = item

            if type(evidence) is not RootCauseEvidence or not evidence.verify(
                hypothesis, content
            ):
                raise RootCauseError("Evidence verification failed")

            if evidence.digest in digests:
                raise RootCauseError("Duplicate evidence")

            digests.add(evidence.digest)

        if digests != set(hypothesis.evidence_digests):
            raise RootCauseError("Incomplete evidence")

        return self.digest_for(hypothesis)

    @staticmethod
    def digest_for(hypothesis):
        if type(hypothesis) is not RootCauseHypothesis:
            raise RootCauseError("Invalid hypothesis")

        data = {
            "version": 1,
            "purpose": "root_cause_review",
            "error_id": hypothesis.error_id,
            "hypothesis_id": hypothesis.hypothesis_id,
            "explanation": hypothesis.explanation,
            "evidence": sorted(hypothesis.evidence_digests),
        }

        return hashlib.sha256(json.dumps(
            data, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()

    def decide(self, hypothesis, materials, expected_digest,
               *, owner_context, accept):
        try:
            authorized = self._authorize(owner_context) is True
        except Exception:
            authorized = False

        if not authorized:
            raise PermissionError("Owner authorization required")

        if type(accept) is not bool:
            raise TypeError("Invalid decision")

        digest = self.prepare(hypothesis, materials)

        if type(expected_digest) is not str or digest != expected_digest:
            raise RootCauseError("Review identity mismatch")

        return RootCauseReview(
            error_id=hypothesis.error_id,
            hypothesis_id=hypothesis.hypothesis_id,
            review_digest=digest,
            decision=(
                RootCauseDecision.ACCEPTED if accept
                else RootCauseDecision.REJECTED
            ),
        )
