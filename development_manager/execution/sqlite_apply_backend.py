from __future__ import annotations

import hashlib
import re
import sqlite3

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from development_manager.execution.memory_apply_backend import (
    MemoryApplyBackend,
)

from development_manager.execution.controlled_apply import (
    ApplyBackend,
    ApplyTransaction,
    ApplyFile,
    ApplyConflict,
)

from development_manager.execution.change_rollback import (
    RollbackBackend,
    RollbackPlan,
    RollbackFile,
    RollbackReceipt,
)


MAX_TRANSACTIONS = 32
MAX_JOURNAL_BYTES = 64 * 1024 * 1024


class SQLiteApplyBackend(ApplyBackend, RollbackBackend):
    """Persistent transactional workspace."""

    def __init__(
        self,
        db_path,
        baseline_revision=None,
        files=None,
    ):
        self._path = Path(db_path).absolute()

        creating = baseline_revision is not None or files is not None

        if creating:
            MemoryApplyBackend(baseline_revision, files)

            with self._path.open("xb"):
                pass

            with self._transaction(write=True, initialize=True) as conn:
                conn.execute("""
                    CREATE TABLE workspace (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        revision TEXT NOT NULL
                    )
                """)

                conn.execute("""
                    CREATE TABLE files (
                        path TEXT PRIMARY KEY NOT NULL,
                        content BLOB NOT NULL
                    )
                """)

                conn.execute("""
                    CREATE TABLE journal (
                        transaction_id TEXT PRIMARY KEY NOT NULL,
                        review_id TEXT NOT NULL,
                        review_digest TEXT NOT NULL,
                        proposal_digest TEXT NOT NULL,
                        patch_digest TEXT NOT NULL,
                        original_revision TEXT NOT NULL,
                        applied_revision TEXT NOT NULL,
                        rollback_id TEXT,
                        rollback_revision TEXT
                    )
                """)

                conn.execute("""
                    CREATE TABLE changes (
                        transaction_id TEXT NOT NULL,
                        position INTEGER NOT NULL,
                        path TEXT NOT NULL,
                        operation TEXT NOT NULL,
                        before_content BLOB,
                        after_content BLOB NOT NULL,
                        PRIMARY KEY(transaction_id, position),
                        UNIQUE(transaction_id, path),
                        FOREIGN KEY(transaction_id)
                            REFERENCES journal(transaction_id)
                    )
                """)

                conn.execute(
                    "INSERT INTO workspace VALUES (1, ?)",
                    (baseline_revision,),
                )

                conn.executemany(
                    "INSERT INTO files VALUES (?, ?)",
                    files.items(),
                )

                conn.execute("PRAGMA user_version = 1")

        else:
            with self._transaction() as conn:
                self._load(conn)

    @contextmanager
    def _transaction(self, *, write=False, initialize=False):
        conn = sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True,
            timeout=10,
            isolation_level=None,
        )

        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute(
                "BEGIN IMMEDIATE" if write else "BEGIN"
            )

            if not initialize:
                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                if version != 1:
                    raise RuntimeError("Unsupported database schema")

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    @staticmethod
    def _load(conn):
        row = conn.execute(
            "SELECT revision FROM workspace WHERE id = 1"
        ).fetchone()

        if row is None:
            raise RuntimeError("Missing workspace state")

        files = dict(conn.execute(
            "SELECT path, content FROM files"
        ).fetchall())

        return row[0], files

    def snapshot(self, paths):
        with self._transaction() as conn:
            revision, files = self._load(conn)
            return MemoryApplyBackend(
                revision, files
            ).snapshot(paths)

    def commit(self, transaction):
        if type(transaction) is not ApplyTransaction:
            raise ApplyConflict("Invalid transaction")

        if not isinstance(transaction.transaction_id, str) or not re.fullmatch(
            r"[a-f0-9]{32}", transaction.transaction_id
        ):
            raise ApplyConflict("Invalid transaction ID")

        changes = transaction.changes

        if (
            type(changes) is not tuple
            or not 1 <= len(changes) <= 1000
            or any(type(item) is not ApplyFile for item in changes)
            or any(not isinstance(item.path, str) for item in changes)
            or len({item.path.casefold() for item in changes}) != len(changes)
        ):
            raise ApplyConflict("Invalid transaction changes")

        with self._transaction(write=True) as conn:
            revision, files = self._load(conn)

            if conn.execute(
                "SELECT 1 FROM journal WHERE transaction_id = ?",
                (transaction.transaction_id,),
            ).fetchone():
                raise ApplyConflict("Transaction already committed")

            count = conn.execute(
                "SELECT COUNT(*) FROM journal"
            ).fetchone()[0]

            if count >= MAX_TRANSACTIONS:
                raise RuntimeError("Recovery journal limit reached")

            memory = MemoryApplyBackend(revision, files)
            receipt = memory.commit(transaction)

            used = conn.execute("""
                SELECT COALESCE(SUM(
                    COALESCE(length(before_content), 0)
                    + length(after_content)
                ), 0)
                FROM changes
            """).fetchone()[0]

            required = sum(
                len(item.before or b"") + len(item.after)
                for item in changes
            )

            if used + required > MAX_JOURNAL_BYTES:
                raise RuntimeError("Recovery storage limit reached")

            conn.execute("""
                INSERT INTO journal (
                    transaction_id, review_id, review_digest,
                    proposal_digest, patch_digest,
                    original_revision, applied_revision
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                transaction.transaction_id,
                transaction.review_id,
                transaction.review_digest,
                transaction.proposal_digest,
                transaction.patch_digest,
                revision,
                receipt.new_revision,
            ))

            for index, item in enumerate(changes):
                conn.execute("""
                    INSERT INTO changes VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    transaction.transaction_id,
                    index,
                    item.path,
                    item.operation.value,
                    item.before,
                    item.after,
                ))

                conn.execute("""
                    INSERT INTO files VALUES (?, ?)
                    ON CONFLICT(path)
                    DO UPDATE SET content = excluded.content
                """, (item.path, item.after))

            conn.execute(
                "UPDATE workspace SET revision = ? WHERE id = 1",
                (receipt.new_revision,),
            )

            return receipt

    @staticmethod
    def _read_plan(conn, transaction_id):
        row = conn.execute("""
            SELECT review_id, review_digest,
                   original_revision, applied_revision,
                   rollback_id
            FROM journal WHERE transaction_id = ?
        """, (transaction_id,)).fetchone()

        if row is None:
            return None, (), None

        changes = conn.execute("""
            SELECT path, before_content, after_content
            FROM changes
            WHERE transaction_id = ?
            ORDER BY position
        """, (transaction_id,)).fetchall()

        if not changes:
            raise RuntimeError("Missing recovery data")

        plan = RollbackPlan(
            transaction_id=transaction_id,
            review_id=row[0],
            review_digest=row[1],
            original_revision=row[2],
            applied_revision=row[3],
            files=tuple(
                RollbackFile(
                    path=path,
                    before_sha256=(
                        hashlib.sha256(before).hexdigest()
                        if before is not None else None
                    ),
                    after_sha256=hashlib.sha256(after).hexdigest(),
                )
                for path, before, after in changes
            ),
        )

        return plan, changes, row[4]

    def get_rollback_plan(self, transaction_id):
        with self._transaction() as conn:
            plan, _, _ = self._read_plan(conn, transaction_id)
            return plan

    def rollback(self, plan):
        if type(plan) is not RollbackPlan:
            raise ApplyConflict("Invalid rollback plan")

        with self._transaction(write=True) as conn:
            expected, changes, rolled_back = self._read_plan(
                conn, plan.transaction_id
            )

            if expected is None or expected != plan:
                raise ApplyConflict("Rollback plan mismatch")

            if rolled_back is not None:
                raise ApplyConflict("Transaction already rolled back")

            revision, files = self._load(conn)

            if revision != plan.applied_revision:
                raise ApplyConflict("Workspace revision changed")

            updated = dict(files)

            for path, before, after in changes:
                if updated.get(path) != after:
                    raise ApplyConflict("Applied content has changed")

                if before is None:
                    del updated[path]
                else:
                    updated[path] = before

            MemoryApplyBackend(revision, updated)

            rollback_id = uuid4().hex

            new_revision = hashlib.sha256(
                (revision + rollback_id).encode("ascii")
            ).hexdigest()

            for path, before, _ in changes:
                if before is None:
                    conn.execute(
                        "DELETE FROM files WHERE path = ?",
                        (path,),
                    )
                else:
                    conn.execute(
                        "UPDATE files SET content = ? WHERE path = ?",
                        (before, path),
                    )

            conn.execute("""
                UPDATE journal SET rollback_id = ?,
                    rollback_revision = ?
                WHERE transaction_id = ?
            """, (
                rollback_id, new_revision, plan.transaction_id,
            ))

            conn.execute(
                "UPDATE workspace SET revision = ? WHERE id = 1",
                (new_revision,),
            )

            return RollbackReceipt(
                rollback_id=rollback_id,
                transaction_id=plan.transaction_id,
                previous_revision=revision,
                new_revision=new_revision,
                restored_files=tuple(
                    (item.path, item.before_sha256)
                    for item in plan.files
                ),
            )
