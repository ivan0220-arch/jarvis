from dataclasses import dataclass

from development_manager.knowledge.experience_store import ExperienceStore
from development_manager.knowledge.experience_record import ExperienceOutcome


@dataclass(frozen=True, slots=True)
class LearningMetrics:
    total_experiences: int
    approved_experiences: int
    failed_experiences: int
    unique_errors: int
    unique_families: int
    unique_corrections: int
    conflicting_corrections: int

    @property
    def approved_share(self):
        if not self.total_experiences:
            return None

        return self.approved_experiences / self.total_experiences


class LearningMetricsService:

    def __init__(self, store):
        if type(store) is not ExperienceStore:
            raise TypeError("Invalid experience store")

        self._store = store

    def snapshot(self):
        records = self._store.snapshot()

        positive = tuple(
            item for item in records
            if item.outcome is ExperienceOutcome.APPROVED_CORRECTION
        )

        negative = tuple(
            item for item in records
            if item.outcome is ExperienceOutcome.FAILED_ATTEMPT
        )

        conflicts = (
            {item.correction_digest for item in positive}
            & {item.correction_digest for item in negative}
        )

        return LearningMetrics(
            total_experiences=len(records),
            approved_experiences=len(positive),
            failed_experiences=len(negative),
            unique_errors=len({item.error_id for item in records}),
            unique_families=len({item.family_digest for item in records}),
            unique_corrections=len({
                item.correction_digest for item in records
            }),
            conflicting_corrections=len(conflicts),
        )
