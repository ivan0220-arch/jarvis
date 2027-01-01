from __future__ import annotations

import hashlib
import json
import shutil
import tempfile

from dataclasses import dataclass
from pathlib import Path

from development_manager.execution.sqlite_apply_backend import (
    SQLiteApplyBackend,
)

from development_manager.execution.change_rollback import (
    ControlledRollbackService,
)

from development_manager.execution.code_change_proposal import (
    validate_change_path,
)


class WorkspaceExportError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class WorkspaceExportReceipt:
    transaction_id: str
    revision: str
    directory: Path
    manifest_sha256: str


class ControlledWorkspaceExport:
    def __init__(
        self,
        backend: SQLiteApplyBackend,
        export_root,
        *,
        owner_authorizer,
    ):
        if type(backend) is not SQLiteApplyBackend:
            raise TypeError("Invalid persistent backend")

        if not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        self._backend = backend
        self._root = Path(export_root).resolve(strict=True)

        if not self._root.is_dir():
            raise ValueError("Invalid export directory")

        self._inspection = ControlledRollbackService(
            backend,
            owner_authorizer=owner_authorizer,
        )

    def export(
        self,
        transaction_id,
        expected_digest,
        *,
        owner_context,
    ):
        plan = self._inspection.inspect(
            transaction_id,
            owner_context=owner_context,
        )

        if plan is None or plan.digest != expected_digest:
            raise WorkspaceExportError("Export not authorized")

        paths = tuple(item.path for item in plan.files)

        if not paths or len({p.casefold() for p in paths}) != len(paths):
            raise WorkspaceExportError("Invalid export paths")

        snapshot = self._backend.snapshot(paths)

        if snapshot.baseline_revision != plan.applied_revision:
            raise WorkspaceExportError("Workspace revision changed")

        if len(snapshot.files) != len(plan.files):
            raise WorkspaceExportError("Incomplete snapshot")

        verified = []

        for item, expected in zip(snapshot.files, plan.files):
            validate_change_path(item.path)

            parts = item.path.split("/")

            if any(
                not part
                or part in (".", "..")
                or ":" in part
                or "\\" in part
                or part.rstrip(" .") != part
                for part in parts
            ):
                raise WorkspaceExportError("Unsafe path")

            if item.path != expected.path:
                raise WorkspaceExportError("Snapshot path mismatch")

            if type(item.content) is not bytes:
                raise WorkspaceExportError("Missing content")

            digest = hashlib.sha256(item.content).hexdigest()

            if digest != expected.after_sha256:
                raise WorkspaceExportError("Content hash mismatch")

            verified.append((item.path, item.content, digest))

        directory = Path(tempfile.mkdtemp(
            prefix="jarvis-change-",
            dir=self._root,
        ))

        try:
            for path, content, digest in verified:
                target = directory.joinpath(*path.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)

                with target.open("xb") as file:
                    file.write(content)

                if hashlib.sha256(
                    target.read_bytes()
                ).hexdigest() != digest:
                    raise WorkspaceExportError("Written content mismatch")

            manifest = {
                "schema": 1,
                "transaction_id": transaction_id,
                "review_digest": plan.review_digest,
                "revision": plan.applied_revision,
                "files": [
                    {"path": path, "sha256": digest}
                    for path, _, digest in verified
                ],
            }

            data = json.dumps(
                manifest,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")

            temporary = directory / "manifest.tmp"

            with temporary.open("xb") as file:
                file.write(data)

            temporary.rename(directory / "manifest.json")

            return WorkspaceExportReceipt(
                transaction_id=transaction_id,
                revision=plan.applied_revision,
                directory=directory,
                manifest_sha256=hashlib.sha256(data).hexdigest(),
            )

        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
