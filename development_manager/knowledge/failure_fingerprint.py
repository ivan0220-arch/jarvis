import hashlib
import json

from dataclasses import dataclass

from development_manager.knowledge.error_record import ErrorRecord


@dataclass(frozen=True, slots=True)
class FailureSignature:
    family_digest: str
    exact_digest: str


class FailureFingerprint:

    @staticmethod
    def _digest(data):
        encoded = json.dumps(
            data,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")

        return hashlib.sha256(encoded).hexdigest()

    @classmethod
    def build(cls, record):
        if type(record) is not ErrorRecord:
            raise TypeError("Invalid error record")

        family = cls._digest({
            "version": 1,
            "kind": "failure_family",
            "domain": record.domain.lower(),
            "component": record.component,
            "error_code": record.error_code.upper(),
        })

        exact = cls._digest({
            "version": 1,
            "kind": "failure_exact",
            "family_digest": family,
            "summary": record.summary,
            "expected": record.expected,
            "observed": record.observed,
        })

        return FailureSignature(family, exact)
