from dataclasses import dataclass

from development_manager.knowledge.error_record import ErrorRecord
from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.correction_store import CorrectionStore
from development_manager.knowledge.correction_proposal import CorrectionProposal
from development_manager.knowledge.failure_fingerprint import FailureFingerprint
from development_manager.knowledge.experience_store import ExperienceStore
from development_manager.knowledge.experience_record import (
    ExperienceRecord, ExperienceOutcome, ExperienceError,
)


@dataclass(frozen=True, slots=True)
class ExperienceMatch:
    experience: ExperienceRecord
    correction: CorrectionProposal
    exact: bool

    @property
    def context_key(self):
        return (
            self.correction.baseline_digest,
            self.correction.candidate_digest,
        )


@dataclass(frozen=True, slots=True)
class ExperienceSearchResult:
    matches: tuple[ExperienceMatch, ...]

    @property
    def exact(self):
        return tuple(item for item in self.matches if item.exact)

    @property
    def related(self):
        return tuple(item for item in self.matches if not item.exact)

    @property
    def positive(self):
        return tuple(
            item for item in self.matches
            if item.experience.outcome is ExperienceOutcome.APPROVED_CORRECTION
        )

    @property
    def negative(self):
        return tuple(
            item for item in self.matches
            if item.experience.outcome is ExperienceOutcome.FAILED_ATTEMPT
        )

    @property
    def conflicts(self):
        positive = {item.context_key for item in self.positive}
        negative = {item.context_key for item in self.negative}
        return tuple(sorted(positive & negative))

class ExperienceRetrievalManager:

    def __init__(self, registry, corrections, experiences):
        if type(registry) is not ErrorRegistry:
            raise TypeError("Invalid error registry")

        if type(corrections) is not CorrectionStore:
            raise TypeError("Invalid correction store")

        if type(experiences) is not ExperienceStore:
            raise TypeError("Invalid experience store")

        self._registry = registry
        self._corrections = corrections
        self._experiences = experiences

    def search(self, error, *, limit=1000):
        if type(error) is not ErrorRecord:
            raise TypeError("Invalid error record")

        target = FailureFingerprint.build(error)

        records = self._experiences.find_family(
            target.family_digest, limit=limit
        )

        matches = []

        for record in records:
            original = self._registry.get(record.error_id)
            correction = self._corrections.get(record.correction_id)

            if original is None or correction is None:
                raise ExperienceError("Experience source missing")

            fingerprint = FailureFingerprint.build(original)

            if (
                correction.error_id != record.error_id
                or correction.digest != record.correction_digest
                or fingerprint.family_digest != record.family_digest
                or fingerprint.exact_digest != record.exact_digest
            ):
                raise ExperienceError("Experience identity mismatch")

            matches.append(ExperienceMatch(
                record, correction,
                exact=record.exact_digest == target.exact_digest,
            ))

        matches.sort(key=lambda item: not item.exact)

        return ExperienceSearchResult(tuple(matches))
