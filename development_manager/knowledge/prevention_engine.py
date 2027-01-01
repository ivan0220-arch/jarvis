import hashlib

from enum import StrEnum
from dataclasses import dataclass

from development_manager.knowledge.experience_retrieval import (
    ExperienceRetrievalManager,
)
from development_manager.knowledge.experience_record import ExperienceOutcome
from development_manager.knowledge.correction_manager import CorrectionManager


class PreventionState(StrEnum):
    NO_EXPERIENCE = "no_experience"
    RELATED_EXPERIENCE = "related_experience"
    KNOWN_FAILURE = "known_failure"
    CONFLICTING_EXPERIENCE = "conflicting_experience"
    REVALIDATION_REQUIRED = "revalidation_required"


@dataclass(frozen=True, slots=True)
class PreventionReport:
    state: PreventionState
    baseline_digest: str
    candidate_digest: str
    experience_ids: tuple[str, ...]
    reason: str

    @property
    def requires_owner_review(self):
        return self.state in (
            PreventionState.KNOWN_FAILURE,
            PreventionState.CONFLICTING_EXPERIENCE,
        )


class PreventionEngine:

    def __init__(self, retrieval):
        if type(retrieval) is not ExperienceRetrievalManager:
            raise TypeError("Invalid experience retrieval manager")

        self._retrieval = retrieval

    @staticmethod
    def _digest(content):
        if (
            type(content) is not bytes
            or not 1 <= len(content) <= CorrectionManager.MAX_ARTIFACT_BYTES
        ):
            raise ValueError("Invalid artifact")

        return hashlib.sha256(content).hexdigest()

    def assess(self, error, *, baseline, candidate):
        old = self._digest(baseline)
        new = self._digest(candidate)

        if old == new:
            raise ValueError("Unchanged candidate")

        search = self._retrieval.search(error)
        key = (old, new)

        matches = tuple(
            item for item in search.matches
            if item.context_key == key
        )

        def report(state, reason):
            return PreventionReport(
                state, old, new,
                tuple(item.experience.experience_id for item in (
                    matches or search.matches
                )),
                reason,
            )

        if not search.matches:
            return report(
                PreventionState.NO_EXPERIENCE,
                "No previous experience",
            )

        if key in search.conflicts:
            return report(
                PreventionState.CONFLICTING_EXPERIENCE,
                "Previous outcomes are contradictory",
            )

        if any(
            item.experience.outcome is ExperienceOutcome.FAILED_ATTEMPT
            for item in matches
        ):
            return report(
                PreventionState.KNOWN_FAILURE,
                "Candidate previously failed in this context",
            )

        if any(
            item.exact
            and item.experience.outcome is ExperienceOutcome.APPROVED_CORRECTION
            for item in matches
        ):
            return report(
                PreventionState.REVALIDATION_REQUIRED,
                "Previous correction succeeded; repeat validation",
            )

        return report(
            PreventionState.RELATED_EXPERIENCE,
            "Previous experience does not establish this candidate",
        )
