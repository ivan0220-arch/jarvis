from __future__ import annotations

import re
import sqlite3

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from development_manager.execution.release_validator import (
    ReleaseValidator,
)

from development_manager.execution.release_testing import (
    ReleaseTestingService,
    ReleaseTestReport,
)

from development_manager.execution.versioned_filesystem_apply import (
    FilesystemApplyReceipt,
)

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    TestRunState,
)


class ReleaseManagerError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RegisteredRelease:
    release_id: str
    receipt: FilesystemApplyReceipt
    suite_digest: str
    passed_tests: int
    created_at: str


class ReleaseManager:
    MAX_RELEASES = 128

    def __init__(
        self,
        db_path,
        validator,
        tester,
        *,
        owner_authorizer,
        create=False,
        require_quality=False,
    ):
        if type(validator) is not ReleaseValidator:
            raise TypeError("Invalid validator")

        if type(tester) is not ReleaseTestingService:
            raise TypeError("Invalid tester")

        if not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        if type(require_quality) is not bool:
            raise TypeError("Invalid quality requirement")

        self._require_quality = require_quality

        self._path = Path(db_path).absolute()
        self._validator = validator
        self._tester = tester
        self._owner_authorizer = owner_authorizer

        if create:
            with self._path.open("xb"):
                pass

            with self._transaction(
                write=True, initialize=True
            ) as conn:
                conn.execute("""
                    CREATE TABLE releases (
                        release_id TEXT PRIMARY KEY NOT NULL,
                        transaction_id TEXT NOT NULL,
                        revision TEXT NOT NULL,
                        directory TEXT NOT NULL,
                        suite_digest TEXT NOT NULL,
                        passed_tests INTEGER NOT NULL,
                        created_at TEXT NOT NULL
                    )
                """)

                if self._require_quality:
                    conn.execute("""
                        CREATE TABLE release_quality_evidence (
                            release_id TEXT PRIMARY KEY NOT NULL,
                            source_digest TEXT NOT NULL,
                            quality_digest TEXT NOT NULL,
                            admission_digest TEXT NOT NULL,
                            FOREIGN KEY(release_id) REFERENCES releases(release_id)
                        )
                    """)
                    conn.execute("PRAGMA user_version = 2")
                else:
                    conn.execute("PRAGMA user_version = 1")

        else:
            with self._transaction() as conn:
                conn.execute("SELECT COUNT(*) FROM releases")

    @contextmanager
    def _transaction(self, *, write=False, initialize=False):
        conn = sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True,
            timeout=10,
            isolation_level=None,
        )

        conn.row_factory = sqlite3.Row

        try:
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute(
                "BEGIN IMMEDIATE" if write else "BEGIN"
            )

            if not initialize:
                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                expected = 2 if self._require_quality else 1

                if version != expected:
                    raise ReleaseManagerError("Invalid registry schema")

                if self._require_quality:
                    self._verify_quality_registry(conn)

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    @staticmethod
    def _verify_quality_registry(conn):
        from development_manager.execution.testing_release_admission import (
            ReleaseAdmissionPlan,
        )

        rows = conn.execute("""
            SELECT r.release_id, q.source_digest,
                   q.quality_digest, q.admission_digest
            FROM releases r
            LEFT JOIN release_quality_evidence q
            ON r.release_id = q.release_id
        """)

        for row in rows:
            values = tuple(row)

            if any(
                type(value) is not str
                or re.fullmatch(r"[a-f0-9]{64}", value) is None
                for value in values
            ):
                raise ReleaseManagerError("Missing or invalid quality evidence")

            if ReleaseAdmissionPlan(*values[:3]).digest != values[3]:
                raise ReleaseManagerError("Quality evidence mismatch")

    def _authorize(self, context):
        try:
            allowed = self._owner_authorizer(context) is True
        except Exception:
            allowed = False

        if not allowed:
            raise ReleaseManagerError("Owner authorization required")

    @staticmethod
    def _from_row(row):
        return RegisteredRelease(
            release_id=row["release_id"],
            receipt=FilesystemApplyReceipt(
                transaction_id=row["transaction_id"],
                revision=row["revision"],
                directory=Path(row["directory"]),
                manifest_sha256=row["release_id"],
            ),
            suite_digest=row["suite_digest"],
            passed_tests=row["passed_tests"],
            created_at=row["created_at"],
        )

    async def register(
        self,
        receipt,
        expected_manifest_sha256,
        *,
        owner_context,
        quality_admission=None,
        expected_quality_digest=None,
    ):
        self._authorize(owner_context)

        if type(receipt) is not FilesystemApplyReceipt:
            raise ReleaseManagerError("Invalid release receipt")

        report = await self._tester.run(
            receipt,
            expected_manifest_sha256,
        )

        if (
            type(report) is not ReleaseTestReport
            or not report.successful
            or AutomaticTestingService._classify(
                report.outcome
            ) != TestRunState.PASSED
            or report.transaction_id != receipt.transaction_id
            or report.revision != receipt.revision
            or report.manifest_sha256 != expected_manifest_sha256
            or not isinstance(report.suite_digest, str)
            or re.fullmatch(r"[a-f0-9]{64}", report.suite_digest) is None
        ):
            raise ReleaseManagerError("Release testing failed")

        self._authorize(owner_context)

        verified = self._validator.validate(
            receipt,
            expected_manifest_sha256,
        )

        admission = None

        if self._require_quality:
            from development_manager.execution.testing_release_admission import (
                ReleaseQualityAdmission,
            )

            if type(quality_admission) is not ReleaseQualityAdmission:
                raise ReleaseManagerError("Quality admission required")

            admission = quality_admission.verify(
                verified, expected_quality_digest
            )

            self._authorize(owner_context)

        elif quality_admission is not None or expected_quality_digest is not None:
            raise ReleaseManagerError("Quality registry required")

        registered = RegisteredRelease(
            release_id=verified.manifest_sha256,
            receipt=receipt,
            suite_digest=report.suite_digest,
            passed_tests=report.outcome.passed,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

        with self._transaction(write=True) as conn:
            existing = conn.execute(
                "SELECT 1 FROM releases WHERE release_id = ?",
                (registered.release_id,),
            ).fetchone()

            if existing is not None:
                raise ReleaseManagerError("Release already registered")

            count = conn.execute(
                "SELECT COUNT(*) FROM releases"
            ).fetchone()[0]

            if count >= self.MAX_RELEASES:
                raise ReleaseManagerError("Registry limit reached")

            conn.execute("""
                INSERT INTO releases VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                registered.release_id,
                receipt.transaction_id,
                receipt.revision,
                str(receipt.directory.absolute()),
                registered.suite_digest,
                registered.passed_tests,
                registered.created_at,
            ))

            if admission is not None:
                conn.execute("""
                    INSERT INTO release_quality_evidence VALUES (?, ?, ?, ?)
                """, (
                    admission.manifest_sha256,
                    admission.source_digest,
                    admission.quality_digest,
                    admission.digest,
                ))

        return registered

    def get_release(self, release_id, *, owner_context):
        self._authorize(owner_context)

        if not isinstance(release_id, str) or not re.fullmatch(
            r"[a-f0-9]{64}", release_id
        ):
            raise ReleaseManagerError("Invalid release ID")

        with self._transaction() as conn:
            row = conn.execute(
                "SELECT * FROM releases WHERE release_id = ?",
                (release_id,),
            ).fetchone()

            return self._from_row(row) if row is not None else None

    def list_releases(self, *, owner_context):
        self._authorize(owner_context)

        with self._transaction() as conn:
            rows = conn.execute("""
                SELECT * FROM releases
                ORDER BY created_at, release_id
            """).fetchall()

            return tuple(self._from_row(row) for row in rows)
