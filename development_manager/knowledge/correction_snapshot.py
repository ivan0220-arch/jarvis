import hashlib
import json

from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.knowledge.correction_proposal import (
    CorrectionProposal, CorrectionError,
)


class CorrectionSnapshotArtifact:

    @staticmethod
    def encode(snapshot):
        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid source snapshot")

        return json.dumps({
            "version": 1,
            "kind": "correction_source_snapshot",
            "source_digest": snapshot.digest,
            "files": [
                {
                    "path": path,
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
                for path, content in snapshot.files
            ],
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @classmethod
    def digest(cls, snapshot):
        return hashlib.sha256(cls.encode(snapshot)).hexdigest()

    @classmethod
    def validate_pair(cls, proposal, baseline, candidate):
        if type(proposal) is not CorrectionProposal:
            raise TypeError("Invalid correction proposal")

        if cls.digest(baseline) != proposal.baseline_digest:
            raise CorrectionError("Baseline snapshot mismatch")

        if cls.digest(candidate) != proposal.candidate_digest:
            raise CorrectionError("Candidate snapshot mismatch")

        return True
