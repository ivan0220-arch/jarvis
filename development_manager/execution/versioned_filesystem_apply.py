from __future__ import annotations

import hashlib
import json
import shutil
import tempfile

from dataclasses import dataclass
from pathlib import Path

from development_manager.execution.filesystem_apply_preflight import (
    FilesystemApplyPreflight,
    _directory,
    _read_file,
    _digest,
)

from development_manager.execution.memory_apply_backend import (
    MemoryApplyBackend,
)

from development_manager.execution.code_change_proposal import (
    MAX_FILE_BYTES,
)


class FilesystemApplyError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class FilesystemApplyReceipt:
    transaction_id: str
    revision: str
    directory: Path
    manifest_sha256: str


class VersionedFilesystemApply:
    def __init__(self, preflight, release_root):
        if type(preflight) is not FilesystemApplyPreflight:
            raise TypeError("Invalid preflight service")

        self._preflight = preflight
        self._releases = _directory(release_root)

    def apply(
        self,
        receipt,
        expected_review_digest,
        expected_preflight_digest,
        *,
        owner_context,
        baseline_files,
    ):
        plan = self._preflight.check(
            receipt,
            expected_review_digest,
            owner_context=owner_context,
        )

        if plan.digest != expected_preflight_digest:
            raise FilesystemApplyError("Preflight approval mismatch")

        workspace = Path(plan.workspace_root)
        export_directory = Path(plan.export_directory)

        for root in (workspace, export_directory.parent):
            if (
                self._releases.is_relative_to(root)
                or root.is_relative_to(self._releases)
            ):
                raise FilesystemApplyError("Release directory overlaps")

        MemoryApplyBackend(plan.revision, baseline_files)

        updated = dict(baseline_files)

        for path, content in baseline_files.items():
            current = _read_file(
                workspace,
                tuple(path.split("/")),
                MAX_FILE_BYTES,
            )

            if current != content:
                raise FilesystemApplyError("Baseline content changed")

        for item in plan.files:
            if _digest(updated.get(item.path)) != item.before_sha256:
                raise FilesystemApplyError("Baseline mismatch")

            current = _read_file(
                workspace,
                tuple(item.path.split("/")),
                MAX_FILE_BYTES,
            )

            if _digest(current) != item.before_sha256:
                raise FilesystemApplyError("Original content changed")

            content = _read_file(
                export_directory,
                tuple(item.path.split("/")),
                MAX_FILE_BYTES,
            )

            if _digest(content) != item.after_sha256:
                raise FilesystemApplyError("Export content changed")

            updated[item.path] = content

        MemoryApplyBackend(plan.revision, updated)

        directory = Path(tempfile.mkdtemp(
            prefix="jarvis-release-",
            dir=self._releases,
        ))

        try:
            entries = []

            for path, content in sorted(updated.items()):
                target = directory.joinpath(*path.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)

                with target.open("xb") as file:
                    file.write(content)

                digest = hashlib.sha256(content).hexdigest()

                if _digest(target.read_bytes()) != digest:
                    raise FilesystemApplyError("Written content mismatch")

                entries.append({
                    "path": path,
                    "sha256": digest,
                })

            final_plan = self._preflight.check(
                receipt,
                expected_review_digest,
                owner_context=owner_context,
            )

            if final_plan.digest != plan.digest:
                raise FilesystemApplyError("Preflight changed")

            for path, content in baseline_files.items():
                current = _read_file(
                    workspace,
                    tuple(path.split("/")),
                    MAX_FILE_BYTES,
                )

                if current != content:
                    raise FilesystemApplyError("Baseline content changed")

            manifest = {
                "schema": 1,
                "transaction_id": plan.transaction_id,
                "revision": plan.revision,
                "preflight_digest": plan.digest,
                "files": entries,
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

            return FilesystemApplyReceipt(
                transaction_id=plan.transaction_id,
                revision=plan.revision,
                directory=directory,
                manifest_sha256=hashlib.sha256(data).hexdigest(),
            )

        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
