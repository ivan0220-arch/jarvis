import json
import sqlite3

from pathlib import Path
from dataclasses import asdict
from contextlib import contextmanager, closing

from development_manager.knowledge.correction_manager import CorrectionManager
from development_manager.knowledge.correction_proposal import (
    CorrectionProposal, CorrectionError,
)


class CorrectionStore:
    MAX_RECORDS = 10000

    def __init__(self, path, manager, *, create=False):
        if type(manager) is not CorrectionManager:
            raise TypeError("Invalid correction manager")

        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        self._manager = manager
        self._path = Path(path).absolute()

        if create:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("xb"):
                pass

            with self._connect() as conn:
                conn.execute("""
                    CREATE TABLE corrections (
                        correction_id TEXT PRIMARY KEY NOT NULL,
                        error_id TEXT NOT NULL,
                        digest TEXT NOT NULL,
                        payload TEXT NOT NULL
                    )
                """)
                conn.execute("""
                    CREATE INDEX idx_correction_error
                    ON corrections(error_id)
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
            raise CorrectionError("Invalid correction store schema")

    @staticmethod
    def _decode(row):
        if row is None:
            return None

        try:
            payload = row["payload"]

            if type(payload) is not str or len(payload) > 65536:
                raise CorrectionError("Invalid stored payload")

            proposal = CorrectionProposal(**json.loads(payload))

            if (
                proposal.correction_id != row["correction_id"]
                or proposal.error_id != row["error_id"]
                or proposal.digest != row["digest"]
            ):
                raise CorrectionError("Correction integrity mismatch")

            return proposal

        except (ValueError, TypeError, RecursionError) as exc:
            raise CorrectionError("Invalid stored correction") from exc

    def get(self, correction_id):
        with self._connect() as conn:
            self._validate(conn)
            return self._decode(conn.execute(
                "SELECT * FROM corrections WHERE correction_id = ?",
                (correction_id,),
            ).fetchone())

    def list_for_error(self, error_id, limit=100):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid query limit")

        with self._connect() as conn:
            self._validate(conn)
            return tuple(self._decode(row) for row in conn.execute(
                "SELECT * FROM corrections WHERE error_id = ? "
                "ORDER BY rowid DESC LIMIT ?",
                (error_id, limit),
            ))

    def register(self, proposal, *, baseline, candidate):
        self._manager.validate(
            proposal, baseline=baseline, candidate=candidate
        )

        payload = json.dumps(
            asdict(proposal),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._validate(conn)

            existing = self._decode(conn.execute(
                "SELECT * FROM corrections WHERE correction_id = ?",
                (proposal.correction_id,),
            ).fetchone())

            if existing is not None:
                if existing != proposal:
                    raise CorrectionError("Correction identity conflict")
                return existing

            count = conn.execute(
                "SELECT COUNT(*) FROM corrections"
            ).fetchone()[0]

            if count >= self.MAX_RECORDS:
                raise CorrectionError("Correction store limit exceeded")

            conn.execute("""
                INSERT INTO corrections VALUES (?, ?, ?, ?)
            """, (
                proposal.correction_id,
                proposal.error_id,
                proposal.digest,
                payload,
            ))

        return proposal
