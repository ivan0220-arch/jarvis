import re

from dataclasses import dataclass, field
from uuid import uuid4


class RootCauseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class RootCauseHypothesis:
    error_id: str
    explanation: str = field(repr=False)
    evidence_digests: tuple[str, ...] = ()
    hypothesis_id: str = field(
        default_factory=lambda: uuid4().hex
    )

    def __post_init__(self):
        for value in (self.error_id, self.hypothesis_id):
            if type(value) is not str or not re.fullmatch(
                r"[a-f0-9]{32}", value
            ):
                raise RootCauseError("Invalid identity")

        if (
            type(self.explanation) is not str
            or not self.explanation.strip()
            or len(self.explanation) > 4096
            or not self.explanation.isprintable()
        ):
            raise RootCauseError("Invalid explanation")

        if (
            type(self.evidence_digests) is not tuple
            or len(self.evidence_digests) > 32
        ):
            raise RootCauseError("Invalid evidence collection")

        for digest in self.evidence_digests:
            if type(digest) is not str or not re.fullmatch(
                r"[a-f0-9]{64}", digest
            ):
                raise RootCauseError("Invalid evidence digest")

        if len(set(self.evidence_digests)) != len(self.evidence_digests):
            raise RootCauseError("Duplicate evidence")
