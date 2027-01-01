import hashlib
import json
import re

from enum import StrEnum
from dataclasses import dataclass

from development_manager.knowledge.root_cause import (
    RootCauseHypothesis,
)

class EvidenceKind(StrEnum):
    DIAGNOSTIC = "diagnostic"
    CONTROLLED_TEST = "controlled_test"
    OWNER_OBSERVATION = "owner_observation"
    REFERENCE_DOCUMENT = "reference_document"

@dataclass(frozen=True, slots=True)
class RootCauseEvidence:
    error_id: str
    hypothesis_id: str
    kind: EvidenceKind
    content_sha256: str

    MAX_BYTES = 1024 * 1024

    def __post_init__(self):
        for value in (self.error_id, self.hypothesis_id):
            if type(value) is not str or not re.fullmatch(
                r"[a-f0-9]{32}", value
            ):
                raise ValueError("Invalid evidence identity")

        if type(self.kind) is not EvidenceKind:
            raise ValueError("Invalid evidence kind")

        if type(self.content_sha256) is not str or not re.fullmatch(
            r"[a-f0-9]{64}", self.content_sha256
        ):
            raise ValueError("Invalid content digest")

    @classmethod
    def capture(cls, hypothesis, kind, content):
        if type(hypothesis) is not RootCauseHypothesis:
            raise TypeError("Invalid hypothesis")

        if type(content) is not bytes or not 1 <= len(content) <= cls.MAX_BYTES:
            raise ValueError("Invalid evidence content")

        return cls(
            hypothesis.error_id,
            hypothesis.hypothesis_id,
            kind,
            hashlib.sha256(content).hexdigest(),
        )

    @property
    def digest(self):
        data = {
            "version": 1,
            "error_id": self.error_id,
            "hypothesis_id": self.hypothesis_id,
            "kind": self.kind.value,
            "content_sha256": self.content_sha256,
        }

        return hashlib.sha256(json.dumps(
            data, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()

    def verify(self, hypothesis, content):
        return (
            type(hypothesis) is RootCauseHypothesis
            and hypothesis.error_id == self.error_id
            and hypothesis.hypothesis_id == self.hypothesis_id
            and self.digest in hypothesis.evidence_digests
            and type(content) is bytes
            and 1 <= len(content) <= self.MAX_BYTES
            and hashlib.sha256(content).hexdigest()
                == self.content_sha256
        )
