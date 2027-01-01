import hashlib
import json
import re

from uuid import uuid4
from dataclasses import dataclass, field, asdict


class CorrectionError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CorrectionProposal:
    error_id: str
    hypothesis_id: str
    review_digest: str
    baseline_digest: str
    candidate_digest: str
    description: str = field(repr=False)
    expected_result: str = field(repr=False)
    correction_id: str = field(
        default_factory=lambda: uuid4().hex
    )

    def __post_init__(self):
        for name in ("error_id", "hypothesis_id", "correction_id"):
            value = getattr(self, name)
            if type(value) is not str or not re.fullmatch(
                r"[a-f0-9]{32}", value
            ):
                raise CorrectionError(f"Invalid {name}")

        for name in (
            "review_digest", "baseline_digest", "candidate_digest",
        ):
            value = getattr(self, name)
            if type(value) is not str or not re.fullmatch(
                r"[a-f0-9]{64}", value
            ):
                raise CorrectionError(f"Invalid {name}")

        if self.baseline_digest == self.candidate_digest:
            raise CorrectionError("Unchanged candidate")

        for value in (self.description, self.expected_result):
            if (
                type(value) is not str
                or not value.strip()
                or len(value) > 4096
                or not value.isprintable()
            ):
                raise CorrectionError("Invalid correction description")

    @property
    def digest(self):
        return hashlib.sha256(json.dumps(
            {"version": 1, **asdict(self)},
            sort_keys=True, separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
