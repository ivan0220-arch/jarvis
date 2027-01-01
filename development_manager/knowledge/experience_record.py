import hashlib
import json
import re

from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, field, asdict
from enum import StrEnum
from uuid import uuid4


class ExperienceOutcome(StrEnum):
    APPROVED_CORRECTION = "approved_correction"
    FAILED_ATTEMPT = "failed_attempt"


class ExperienceError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ExperienceRecord:
    error_id: str
    correction_id: str
    correction_digest: str
    family_digest: str
    exact_digest: str
    validation_digest: str
    owner_review_digest: str
    outcome: ExperienceOutcome
    experience_id: str = field(
        default_factory=lambda: uuid4().hex
    )
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def __post_init__(self):
        for name in ("error_id", "correction_id", "experience_id"):
            value = getattr(self, name)
            if type(value) is not str or not re.fullmatch(
                r"[a-f0-9]{32}", value
            ):
                raise ExperienceError(f"Invalid {name}")

        for name in (
            "correction_digest", "family_digest", "exact_digest",
            "validation_digest", "owner_review_digest",
        ):
            value = getattr(self, name)
            if type(value) is not str or not re.fullmatch(
                r"[a-f0-9]{64}", value
            ):
                raise ExperienceError(f"Invalid {name}")

        if type(self.outcome) is not ExperienceOutcome:
            raise ExperienceError("Invalid outcome")

        if (
            type(self.created_at) is not datetime
            or self.created_at.utcoffset() != timedelta(0)
        ):
            raise ExperienceError("Invalid timestamp")

    @property
    def digest(self):
        data = asdict(self)
        data["created_at"] = self.created_at.isoformat()
        return hashlib.sha256(json.dumps(
            {"version": 1, **data},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
