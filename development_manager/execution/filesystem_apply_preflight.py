from __future__ import annotations

import hashlib
import json
import stat

from dataclasses import dataclass, asdict
from pathlib import Path

from development_manager.execution.sqlite_apply_backend import (
    SQLiteApplyBackend,
)

from development_manager.execution.change_rollback import (
    ControlledRollbackService,
    RollbackFile,
)

from development_manager.execution.controlled_workspace_export import (
    WorkspaceExportReceipt,
)

from development_manager.execution.code_change_proposal import (
    validate_change_path,
    MAX_FILE_BYTES,
)


class FilesystemPreflightError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class FilesystemApplyPlan:
    transaction_id: str
    revision: str
    workspace_root: str
    export_directory: str
    manifest_sha256: str
    files: tuple[RollbackFile, ...]

    @property
    def digest(self):
        return hashlib.sha256(
            json.dumps(
                asdict(self),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()


def _is_link(info):
    return (
        stat.S_ISLNK(info.st_mode)
        or bool(
            getattr(info, "st_file_attributes", 0)
            & 0x400
        )
    )


def _directory(path):
    path = Path(path).absolute()
    info = path.lstat()

    if _is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise FilesystemPreflightError("Unsafe directory")

    return path.resolve(strict=True)


def _read_file(root, parts, limit):
    current = root

    _directory(current)

    for index, part in enumerate(parts):
        if (
            not part
            or part in (".", "..")
            or ":" in part
            or "\\" in part
            or part.rstrip(" .") != part
        ):
            raise FilesystemPreflightError("Unsafe path")

        current = current / part

        try:
            info = current.lstat()
        except FileNotFoundError:
            return None

        if _is_link(info):
            raise FilesystemPreflightError("Link not allowed")

        last = index == len(parts) - 1

        if not last:
            if not stat.S_ISDIR(info.st_mode):
                raise FilesystemPreflightError("Invalid parent")
        else:
            if not stat.S_ISREG(info.st_mode):
                raise FilesystemPreflightError("Invalid file")

    if info.st_size > limit:
        raise FilesystemPreflightError("File size exceeded")

    with current.open("rb") as file:
        data = file.read(limit + 1)

    if len(data) > limit:
        raise FilesystemPreflightError("File size exceeded")

    return data


def _digest(content):
    if content is None:
        return None

    return hashlib.sha256(content).hexdigest()


class FilesystemApplyPreflight:
    def __init__(
        self,
        backend,
        workspace_root,
        export_root,
        *,
        owner_authorizer,
    ):
        if type(backend) is not SQLiteApplyBackend:
            raise TypeError("Invalid persistent backend")

        if not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        self._workspace = _directory(workspace_root)
        self._exports = _directory(export_root)

        if (
            self._workspace.is_relative_to(self._exports)
            or self._exports.is_relative_to(self._workspace)
        ):
            raise FilesystemPreflightError("Directories overlap")

        self._inspection = ControlledRollbackService(
            backend,
            owner_authorizer=owner_authorizer,
        )

        self._backend = backend

    def check(
        self,
        receipt,
        expected_digest,
        *,
        owner_context,
    ):
        if type(receipt) is not WorkspaceExportReceipt:
            raise FilesystemPreflightError("Invalid export receipt")

        plan = self._inspection.inspect(
            receipt.transaction_id,
            owner_context=owner_context,
        )

        if plan is None or plan.digest != expected_digest:
            raise FilesystemPreflightError("Preflight not authorized")

        snapshot = self._backend.snapshot(
            tuple(item.path for item in plan.files)
        )

        if (
            receipt.revision != plan.applied_revision
            or snapshot.baseline_revision != plan.applied_revision
        ):
            raise FilesystemPreflightError("Revision changed")

        directory = Path(receipt.directory).absolute()

        if directory.parent != self._exports:
            raise FilesystemPreflightError("Invalid export location")

        directory = _directory(directory)

        manifest = {
            "schema": 1,
            "transaction_id": plan.transaction_id,
            "review_digest": plan.review_digest,
            "revision": plan.applied_revision,
            "files": [
                {
                    "path": item.path,
                    "sha256": item.after_sha256,
                }
                for item in plan.files
            ],
        }

        expected = json.dumps(
            manifest,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

        actual = _read_file(
            directory,
            ("manifest.json",),
            1024 * 1024,
        )

        if actual != expected or _digest(actual) != receipt.manifest_sha256:
            raise FilesystemPreflightError("Manifest mismatch")

        for item in plan.files:
            validate_change_path(item.path)
            parts = tuple(item.path.split("/"))

            exported = _read_file(
                directory,
                parts,
                MAX_FILE_BYTES,
            )

            original = _read_file(
                self._workspace,
                parts,
                MAX_FILE_BYTES,
            )

            if _digest(exported) != item.after_sha256:
                raise FilesystemPreflightError("Export content changed")

            if _digest(original) != item.before_sha256:
                raise FilesystemPreflightError("Original content changed")

        return FilesystemApplyPlan(
            transaction_id=plan.transaction_id,
            revision=plan.applied_revision,
            workspace_root=str(self._workspace),
            export_directory=str(directory),
            manifest_sha256=receipt.manifest_sha256,
            files=plan.files,
        )
