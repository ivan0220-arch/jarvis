import json
import hashlib
import sqlite3

from pathlib import Path
from dataclasses import dataclass
from contextlib import contextmanager, closing

from development_manager.knowledge.root_cause import (
    RootCauseHypothesis, RootCauseError,
)
from development_manager.knowledge.root_cause_review import (
    RootCauseReviewer, RootCauseReview, RootCauseDecision,
)


@dataclass(frozen=True, slots=True)
class ReviewedCause:
    hypothesis: RootCauseHypothesis
    review: RootCauseReview


def decision_digest(review):
    data = (
        "root-cause-decision-v1:"
        + review.review_digest + ":" + review.decision.value
    )
    return hashlib.sha256(data.encode("ascii")).hexdigest()


class RootCauseStore:
    MAX_RECORDS = 10000

    def __init__(self, path, registry, *, owner_authorizer, create=False):
        self._reviewer = RootCauseReviewer(
            registry, owner_authorizer=owner_authorizer
        )
        self._path = Path(path).absolute()

        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        if create:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("xb"):
                pass

            with self._connect() as conn:
                conn.execute("""
                    CREATE TABLE root_causes (
                        hypothesis_id TEXT PRIMARY KEY NOT NULL,
                        error_id TEXT NOT NULL,
                        explanation TEXT NOT NULL,
                        evidence TEXT NOT NULL,
                        review_digest TEXT NOT NULL,
                        decision TEXT NOT NULL,
                        decision_digest TEXT NOT NULL
                    )
                """)
                conn.execute("PRAGMA user_version = 1")
        else:
            with self._connect() as conn:
                self._validate(conn)

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True, timeout=10,
        )) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA synchronous = FULL")
            with conn:
                yield conn

    @staticmethod
    def _validate(conn):
        if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise RootCauseError("Invalid store schema")

    @staticmethod
    def _decode(row):
        if row is None:
            return None

        evidence = json.loads(row["evidence"])

        if type(evidence) is not list or not evidence:
            raise RootCauseError("Invalid stored evidence")

        item = RootCauseHypothesis(
            error_id=row["error_id"],
            explanation=row["explanation"],
            evidence_digests=tuple(evidence),
            hypothesis_id=row["hypothesis_id"],
        )

        digest = RootCauseReviewer.digest_for(item)

        if digest != row["review_digest"]:
            raise RootCauseError("Stored review digest mismatch")

        review = RootCauseReview(
            item.error_id,
            item.hypothesis_id,
            digest,
            RootCauseDecision(row["decision"]),
        )

        if decision_digest(review) != row["decision_digest"]:
            raise RootCauseError("Stored decision digest mismatch")

        return ReviewedCause(item, review)

    def get(self, hypothesis_id):
        with self._connect() as conn:
            self._validate(conn)
            return self._decode(conn.execute(
                "SELECT * FROM root_causes WHERE hypothesis_id = ?",
                (hypothesis_id,),
            ).fetchone())

    def prepare(self, hypothesis, materials):
        return self._reviewer.prepare(hypothesis, materials)

    def register(self, hypothesis, materials, expected_digest,
                 *, owner_context, accept):

        review = self._reviewer.decide(
            hypothesis, materials, expected_digest,
            owner_context=owner_context, accept=accept,
        )

        result = ReviewedCause(hypothesis, review)

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._validate(conn)

            existing = self._decode(conn.execute(
                "SELECT * FROM root_causes WHERE hypothesis_id = ?",
                (hypothesis.hypothesis_id,),
            ).fetchone())

            if existing is not None:
                if existing != result:
                    raise RootCauseError("Review identity conflict")
                return existing

            count = conn.execute(
                "SELECT COUNT(*) FROM root_causes"
            ).fetchone()[0]

            if count >= self.MAX_RECORDS:
                raise RootCauseError("Root cause store limit exceeded")

            conn.execute("""
                INSERT INTO root_causes VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                hypothesis.hypothesis_id,
                hypothesis.error_id,
                hypothesis.explanation,
                json.dumps(hypothesis.evidence_digests),
                review.review_digest,
                review.decision.value,
                decision_digest(review),
            ))

        return result
