from __future__ import annotations

import hashlib
import json
import re

from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4


MAX_FILE_BYTES = 256 * 1024
MAX_PROPOSAL_BYTES = 1024 * 1024
MAX_FILES = 20


class CodeProposalError(ValueError):
    pass


class ChangeOperation(StrEnum):
    CREATE = "create"
    MODIFY = "modify"


def validate_change_path(path: str) -> None:
    if not isinstance(path, str) or not path or len(path) > 240:
        raise CodeProposalError("Invalid change path")

    parts = path.split("/")

    if (
        len(parts) < 2
        or parts[0] not in {"development_manager", "jarvis"}
        or not parts[-1].endswith(".py")
    ):
        raise CodeProposalError("Path outside supported source files")

    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"COM{i}" for i in range(1, 10))
    reserved.update(f"LPT{i}" for i in range(1, 10))

    for part in parts:
        if (
            not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", part)
            or part.endswith(".")
            or part.upper().split(".")[0] in reserved
            or part.casefold() in {"storage", "__pycache__", "secrets"}
        ):
            raise CodeProposalError("Unsafe change path")


@dataclass(frozen=True, slots=True)
class ProposedFileChange:
    path: str
    operation: ChangeOperation
    content: str = field(repr=False)
    base_sha256: str | None = None

    def __post_init__(self):
        validate_change_path(self.path)

        if not isinstance(self.operation, ChangeOperation):
            raise CodeProposalError("Invalid change operation")

        if (
            not isinstance(self.content, str)
            or len(self.content) > MAX_FILE_BYTES
            or "\x00" in self.content
        ):
            raise CodeProposalError("Invalid file content")

        try:
            size = len(self.content.encode("utf-8"))
        except UnicodeError:
            raise CodeProposalError("Invalid content encoding") from None

        if size > MAX_FILE_BYTES:
            raise CodeProposalError("File size limit exceeded")

        if self.operation == ChangeOperation.CREATE:
            if self.base_sha256 is not None:
                raise CodeProposalError("New file cannot have base hash")

        elif (
            not isinstance(self.base_sha256, str)
            or not re.fullmatch(r"[a-f0-9]{64}", self.base_sha256)
        ):
            raise CodeProposalError("Modification requires base hash")

    @property
    def content_sha256(self) -> str:
        return hashlib.sha256(
            self.content.encode("utf-8")
        ).hexdigest()

    @property
    def size_bytes(self) -> int:
        return len(self.content.encode("utf-8"))


@dataclass(frozen=True, slots=True)
class CodeChangeProposal:
    task_id: str
    summary: str = field(repr=False)
    changes: tuple[ProposedFileChange, ...]
    proposal_id: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self):
        for value in (self.task_id, self.proposal_id):
            if not isinstance(value, str) or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value
            ):
                raise CodeProposalError("Invalid proposal identity")

        if (
            not isinstance(self.summary, str)
            or not self.summary.strip()
            or len(self.summary) > 1000
        ):
            raise CodeProposalError("Invalid proposal summary")

        if (
            not isinstance(self.changes, tuple)
            or not 1 <= len(self.changes) <= MAX_FILES
            or any(
                not isinstance(item, ProposedFileChange)
                for item in self.changes
            )
        ):
            raise CodeProposalError("Invalid proposal changes")

        paths = [item.path.casefold() for item in self.changes]

        if len(set(paths)) != len(paths):
            raise CodeProposalError("Duplicate change paths")

        for path in paths:
            if any(other.startswith(path + "/") for other in paths):
                raise CodeProposalError("Conflicting change paths")

        if sum(item.size_bytes for item in self.changes) > MAX_PROPOSAL_BYTES:
            raise CodeProposalError("Proposal size limit exceeded")

    @property
    def digest(self) -> str:
        payload = {
            "proposal_id": self.proposal_id,
            "task_id": self.task_id,
            "summary": self.summary,
            "changes": [
                {
                    "path": item.path,
                    "operation": item.operation.value,
                    "base_sha256": item.base_sha256,
                    "content_sha256": item.content_sha256,
                }
                for item in self.changes
            ],
        }

        return hashlib.sha256(
            json.dumps(
                payload, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
