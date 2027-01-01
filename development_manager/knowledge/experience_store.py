import json
import sqlite3

from pathlib import Path
from datetime import datetime
from dataclasses import asdict
from contextlib import contextmanager, closing

from development_manager.knowledge.experience_admission import (
    ExperienceAdmission, ExperienceAdmissionPlan,
)
from development_manager.knowledge.experience_record import (
    ExperienceRecord, ExperienceOutcome, ExperienceError,
)


class ExperienceStore:
    MAX_RECORDS = 10000

    def __init__(self, path, admission, *, create=False):
        if type(admission) is not ExperienceAdmission:
            raise TypeError("Invalid experience admission")

        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        self._admission = admission
        self._path = Path(path).absolute()

        if create:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("xb"):
                pass

            with self._connect() as conn:
                conn.execute("""
                    CREATE TABLE experiences (
                        experience_id TEXT PRIMARY KEY NOT NULL,
                        owner_review_digest TEXT UNIQUE NOT NULL,
                        family_digest TEXT NOT NULL,
                        outcome TEXT NOT NULL,
                        digest TEXT NOT NULL,
                        payload TEXT NOT NULL
                    )
                """)
                conn.execute("""
                    CREATE INDEX idx_experience_family
                    ON experiences(family_digest)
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
            raise ExperienceError("Invalid experience store schema")

    @staticmethod
    def _decode(row):
        if row is None:
            return None

        try:
            payload = row["payload"]

            if type(payload) is not str or len(payload) > 8192:
                raise ExperienceError("Invalid experience payload")

            data = json.loads(payload)
            data["created_at"] = datetime.fromisoformat(data["created_at"])
            data["outcome"] = ExperienceOutcome(data["outcome"])

            record = ExperienceRecord(**data)

            plan = ExperienceAdmissionPlan(
                error_id=record.error_id,
                correction_id=record.correction_id,
                correction_digest=record.correction_digest,
                family_digest=record.family_digest,
                exact_digest=record.exact_digest,
                validation_digest=record.validation_digest,
                outcome=record.outcome,
            )

            if (
                record.experience_id != row["experience_id"]
                or record.family_digest != row["family_digest"]
                or record.outcome.value != row["outcome"]
                or record.owner_review_digest != row["owner_review_digest"]
                or record.owner_review_digest != plan.digest
                or record.digest != row["digest"]
            ):
                raise ExperienceError("Experience integrity mismatch")

            return record

        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise ExperienceError("Invalid stored experience") from exc

    def get(self, experience_id):
        with self._connect() as conn:
            self._validate(conn)
            return self._decode(conn.execute(
                "SELECT * FROM experiences WHERE experience_id = ?",
                (experience_id,),
            ).fetchone())

    def count(self):
        with self._connect() as conn:
            self._validate(conn)
            return conn.execute(
                "SELECT COUNT(*) FROM experiences"
            ).fetchone()[0]

    def register(self, correction_id, expected_digest, *,
                 owner_context, **validation_context):

        record = self._admission.admit(
            correction_id, expected_digest,
            owner_context=owner_context,
            **validation_context,
        )

        payload = asdict(record)
        payload["created_at"] = record.created_at.isoformat()
        payload = json.dumps(payload, sort_keys=True)

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._validate(conn)

            existing = self._decode(conn.execute(
                "SELECT * FROM experiences WHERE owner_review_digest = ?",
                (record.owner_review_digest,),
            ).fetchone())

            if existing is not None:
                return existing

            count = conn.execute(
                "SELECT COUNT(*) FROM experiences"
            ).fetchone()[0]

            if count >= self.MAX_RECORDS:
                raise ExperienceError("Experience store limit exceeded")

            conn.execute("""
                INSERT INTO experiences VALUES (?, ?, ?, ?, ?, ?)
            """, (
                record.experience_id,
                record.owner_review_digest,
                record.family_digest,
                record.outcome.value,
                record.digest,
                payload,
            ))

        return record

    def find_family(self, family_digest, *, limit=1000):
        if (
            type(family_digest) is not str
            or len(family_digest) != 64
            or any(c not in "0123456789abcdef" for c in family_digest)
        ):
            raise ValueError("Invalid family digest")

        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid experience search limit")

        with self._connect() as conn:
            self._validate(conn)

            rows = conn.execute(
                "SELECT * FROM experiences WHERE family_digest = ? "
                "ORDER BY rowid DESC LIMIT ?",
                (family_digest, limit + 1),
            ).fetchall()

            if len(rows) > limit:
                raise ExperienceError("Experience search incomplete")

            return tuple(self._decode(row) for row in rows)

    def snapshot(self):
        with self._connect() as conn:
            self._validate(conn)

            rows = conn.execute(
                "SELECT * FROM experiences ORDER BY rowid LIMIT ?",
                (self.MAX_RECORDS + 1,),
            ).fetchall()

            if len(rows) > self.MAX_RECORDS:
                raise ExperienceError("Experience capacity exceeded")

            return tuple(self._decode(row) for row in rows)
