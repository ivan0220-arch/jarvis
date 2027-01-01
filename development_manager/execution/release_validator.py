from __future__ import annotations

import hashlib
import json
import re
import stat

from dataclasses import dataclass, field
from pathlib import Path

from development_manager.execution.versioned_filesystem_apply import (
    FilesystemApplyReceipt,
)

from development_manager.execution.filesystem_apply_preflight import (
    _directory,
    _read_file,
    _is_link,
)

from development_manager.execution.code_change_proposal import (
    validate_change_path,
    MAX_FILE_BYTES,
)

from development_manager.execution.memory_apply_backend import (
    MemoryApplyBackend,
)


class ReleaseValidationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ReleaseFile:
    path: str
    sha256: str
    content: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class ValidatedRelease:
    transaction_id: str
    revision: str
    manifest_sha256: str
    preflight_digest: str
    files: tuple[ReleaseFile, ...]

    def as_baseline(self):
        return {
            item.path: item.content
            for item in self.files
        }


def _hex(value, pattern):
    return (
        isinstance(value, str)
        and re.fullmatch(pattern, value) is not None
    )


class ReleaseValidator:
    def __init__(self, release_root):
        self._root = _directory(release_root)

    def validate(self, receipt, expected_manifest_sha256):
        try:
            return self._validate(
                receipt,
                expected_manifest_sha256,
            )
        except ReleaseValidationError:
            raise
        except Exception:
            raise ReleaseValidationError(
                "Release verification failed"
            ) from None

    def _validate(self, receipt, expected_digest):
        if type(receipt) is not FilesystemApplyReceipt:
            raise ReleaseValidationError("Invalid receipt")

        if (
            not _hex(expected_digest, r"[a-f0-9]{64}")
            or receipt.manifest_sha256 != expected_digest
        ):
            raise ReleaseValidationError("Unapproved manifest")

        directory = Path(receipt.directory).absolute()

        if directory.parent != self._root:
            raise ReleaseValidationError("Invalid release location")

        directory = _directory(directory)

        raw = _read_file(
            directory,
            ("manifest.json",),
            1024 * 1024,
        )

        if raw is None:
            raise ReleaseValidationError("Incomplete release")

        if hashlib.sha256(raw).hexdigest() != expected_digest:
            raise ReleaseValidationError("Manifest hash mismatch")

        manifest = json.loads(raw)

        if (
            type(manifest) is not dict
            or set(manifest) != {
                "schema",
                "transaction_id",
                "revision",
                "preflight_digest",
                "files",
            }
            or type(manifest["schema"]) is not int
            or manifest["schema"] != 1
            or manifest["transaction_id"] != receipt.transaction_id
            or manifest["revision"] != receipt.revision
            or not _hex(manifest["transaction_id"], r"[a-f0-9]{32}")
            or not _hex(manifest["revision"], r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
            or not _hex(manifest["preflight_digest"], r"[a-f0-9]{64}")
        ):
            raise ReleaseValidationError("Invalid manifest")

        canonical = json.dumps(
            manifest,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

        if canonical != raw:
            raise ReleaseValidationError("Noncanonical manifest")

        entries = manifest["files"]

        if type(entries) is not list or not 1 <= len(entries) <= 1000:
            raise ReleaseValidationError("Invalid file count")

        verified = []
        seen = set()
        total = 0

        for entry in entries:
            if (
                type(entry) is not dict
                or set(entry) != {"path", "sha256"}
                or not _hex(entry["sha256"], r"[a-f0-9]{64}")
            ):
                raise ReleaseValidationError("Invalid file entry")

            path = entry["path"]
            validate_change_path(path)

            if path.casefold() in seen:
                raise ReleaseValidationError("Duplicate path")

            seen.add(path.casefold())

            content = _read_file(
                directory,
                tuple(path.split("/")),
                MAX_FILE_BYTES,
            )

            if content is None:
                raise ReleaseValidationError("Missing release file")

            total += len(content)

            if total > 16 * 1024 * 1024:
                raise ReleaseValidationError("Release too large")

            actual = hashlib.sha256(content).hexdigest()

            if actual != entry["sha256"]:
                raise ReleaseValidationError("File hash mismatch")

            verified.append(
                ReleaseFile(path, actual, content)
            )

        files = {
            item.path: item.content
            for item in verified
        }

        MemoryApplyBackend(receipt.revision, files)

        self._verify_directory(
            directory,
            set(files) | {"manifest.json"},
        )

        return ValidatedRelease(
            transaction_id=receipt.transaction_id,
            revision=receipt.revision,
            manifest_sha256=expected_digest,
            preflight_digest=manifest["preflight_digest"],
            files=tuple(verified),
        )

    @staticmethod
    def _verify_directory(directory, expected_files):
        expected_dirs = set()

        for path in expected_files:
            parts = path.split("/")

            for index in range(1, len(parts)):
                expected_dirs.add("/".join(parts[:index]))

        found = set()
        pending = [directory]

        while pending:
            current = pending.pop()

            for child in current.iterdir():
                relative = child.relative_to(directory).as_posix()
                info = child.lstat()

                if _is_link(info):
                    raise ReleaseValidationError("Link not allowed")

                if stat.S_ISDIR(info.st_mode):
                    if relative not in expected_dirs:
                        raise ReleaseValidationError("Unexpected directory")

                    pending.append(child)

                elif stat.S_ISREG(info.st_mode):
                    if relative not in expected_files:
                        raise ReleaseValidationError("Unexpected file")

                    found.add(relative)

                else:
                    raise ReleaseValidationError("Unsupported file object")

        if found != expected_files:
            raise ReleaseValidationError("Incomplete release tree")
