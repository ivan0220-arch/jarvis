import sqlite3

from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
from contextlib import contextmanager, closing
from dataclasses import dataclass, asdict

from development_manager.knowledge.prevention_engine import (
    PreventionEngine, PreventionState,
)
from development_manager.knowledge.experience_admission import digest_of
from development_manager.knowledge.experience_record import ExperienceError


@dataclass(frozen=True, slots=True)
class LearningActivityMetrics:
    total_assessments: int
    experience_found: int
    known_failures: int
    conflicting_experience: int
    revalidation_required: int
    owner_reviews_required: int

    @property
    def retrieval_rate(self):
        if not self.total_assessments:
            return None

        return self.experience_found / self.total_assessments


class LearningActivityJournal:
    MAX_EVENTS = 100000

    def __init__(self, path, engine, *, create=False):
        if type(engine) is not PreventionEngine:
            raise TypeError("Invalid prevention engine")

        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        self._engine = engine
        self._path = Path(path).absolute()

        if create:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("xb"):
                pass

            with self._connect() as conn:
                conn.execute("""
                    CREATE TABLE learning_events (
                        event_id TEXT PRIMARY KEY NOT NULL,
                        error_id TEXT NOT NULL,
                        report_digest TEXT NOT NULL,
                        state TEXT NOT NULL,
                        created_at TEXT NOT NULL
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
            conn.execute("PRAGMA synchronous = FULL")
            with conn:
                yield conn

    @staticmethod
    def _validate(conn):
        if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ExperienceError("Invalid activity journal schema")

    def assess(self, error, *, baseline, candidate):
        report = self._engine.assess(
            error, baseline=baseline, candidate=candidate
        )

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._validate(conn)

            count = conn.execute(
                "SELECT COUNT(*) FROM learning_events"
            ).fetchone()[0]

            if count >= self.MAX_EVENTS:
                raise ExperienceError("Activity journal limit exceeded")

            conn.execute("""
                INSERT INTO learning_events VALUES (?, ?, ?, ?, ?)
            """, (
                uuid4().hex,
                error.error_id,
                digest_of(asdict(report)),
                report.state.value,
                datetime.now(timezone.utc).isoformat(),
            ))

        return report

    def metrics(self):
        with self._connect() as conn:
            self._validate(conn)

            counts = {
                PreventionState(state): count
                for state, count in conn.execute(
                    "SELECT state, COUNT(*) "
                    "FROM learning_events GROUP BY state"
                )
            }

        total = sum(counts.values())
        failures = counts.get(PreventionState.KNOWN_FAILURE, 0)
        conflicts = counts.get(PreventionState.CONFLICTING_EXPERIENCE, 0)

        return LearningActivityMetrics(
            total_assessments=total,
            experience_found=total - counts.get(
                PreventionState.NO_EXPERIENCE, 0
            ),
            known_failures=failures,
            conflicting_experience=conflicts,
            revalidation_required=counts.get(
                PreventionState.REVALIDATION_REQUIRED, 0
            ),
            owner_reviews_required=failures + conflicts,
        )
