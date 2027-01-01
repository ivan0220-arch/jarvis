import hashlib
import json
import re
import sqlite3

from pathlib import Path
from dataclasses import dataclass, asdict
from contextlib import contextmanager

from development_manager.execution.testing_performance import PerformanceSample
from development_manager.execution.testing_performance_budget import (
    PerformanceBudget,
    PerformanceEvaluator,
)
from development_manager.execution.testing_profiles import TestPlatform


@dataclass(frozen=True, slots=True)
class PerformanceBaseline:
    sample: PerformanceSample
    budget: PerformanceBudget

    def __post_init__(self):
        if (
            type(self.sample) is not PerformanceSample
            or type(self.budget) is not PerformanceBudget
        ):
            raise TypeError("Invalid baseline")

        if not PerformanceEvaluator.compare(
            self.sample, self.sample, self.budget
        ).successful:
            raise ValueError("Baseline outside performance budget")

    def serialize(self):
        return json.dumps({
            "version": 1,
            "sample": asdict(self.sample),
            "budget": asdict(self.budget),
        }, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

    @property
    def digest(self):
        return hashlib.sha256(self.serialize()).hexdigest()

class PerformanceBaselineStore:
    MAX_BASELINES = 1000

    def __init__(self, path, *, create=False, owner_authorizer=None):
        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        if owner_authorizer is not None and not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        self._path = Path(path).absolute()
        self._authorizer = owner_authorizer

        if create:
            with self._path.open("xb"):
                pass

            with self._transaction(initialize=True) as conn:
                conn.execute("""
                    CREATE TABLE performance_baselines (
                        digest TEXT PRIMARY KEY,
                        payload BLOB NOT NULL
                    )
                """)

                conn.execute("PRAGMA user_version = 1")
        else:
            with self._transaction():
                pass

    @contextmanager
    def _transaction(self, *, initialize=False):
        conn = sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True, timeout=10, isolation_level=None,
        )

        try:
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("BEGIN IMMEDIATE")

            if not initialize:
                if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
                    raise RuntimeError("Invalid baseline schema")

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    def register(self, baseline, expected_digest, *, owner_context):
        if type(baseline) is not PerformanceBaseline:
            raise TypeError("Invalid performance baseline")

        try:
            authorized = (
                self._authorizer is not None
                and self._authorizer(owner_context) is True
            )
        except Exception:
            authorized = False

        if not authorized:
            raise PermissionError("Owner authorization required")

        if expected_digest != baseline.digest:
            raise ValueError("Baseline approval mismatch")

        payload = baseline.serialize()

        with self._transaction() as conn:
            existing = conn.execute(
                "SELECT payload FROM performance_baselines WHERE digest = ?",
                (baseline.digest,),
            ).fetchone()

            if existing is not None:
                if existing[0] != payload:
                    raise RuntimeError("Stored baseline mismatch")

                return baseline.digest

            count = conn.execute(
                "SELECT COUNT(*) FROM performance_baselines"
            ).fetchone()[0]

            if count >= self.MAX_BASELINES:
                raise RuntimeError("Baseline storage limit reached")

            conn.execute(
                "INSERT INTO performance_baselines VALUES (?, ?)",
                (baseline.digest, payload),
            )

            return baseline.digest

    def get(self, digest):
        if type(digest) is not str or not re.fullmatch(
            r"[a-f0-9]{64}", digest
        ):
            raise ValueError("Invalid baseline digest")

        with self._transaction() as conn:
            row = conn.execute(
                "SELECT substr(payload, 1, 16385) "
                "FROM performance_baselines WHERE digest = ?",
                (digest,),
            ).fetchone()

            if row is None:
                return None

            raw = row[0]

        try:
            if (
                type(raw) is not bytes
                or len(raw) > 16384
                or hashlib.sha256(raw).hexdigest() != digest
            ):
                raise ValueError("Baseline integrity mismatch")

            data = json.loads(raw)

            if (
                type(data["version"]) is not int
                or data["version"] != 1
            ):
                raise ValueError("Invalid baseline version")

            fields = dict(data["sample"])
            fields["platform"] = TestPlatform(fields["platform"])
            fields["measurements"] = tuple(fields["measurements"])

            baseline = PerformanceBaseline(
                PerformanceSample(**fields),
                PerformanceBudget(**data["budget"]),
            )

            if baseline.serialize() != raw:
                raise ValueError("Noncanonical baseline")

            return baseline

        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            raise RuntimeError("Invalid stored performance baseline") from None

    def evaluate(self, digest, current):
        baseline = self.get(digest)

        if baseline is None:
            raise RuntimeError("Performance baseline not found")

        return PerformanceEvaluator.compare(
            baseline.sample, current, baseline.budget
        )
