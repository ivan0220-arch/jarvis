from __future__ import annotations

import difflib
import hashlib
import json

from dataclasses import dataclass, field

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ChangeOperation,
    MAX_FILE_BYTES,
    MAX_PROPOSAL_BYTES,
)


MAX_DIFF_LINES = 4000
MAX_PATCH_BYTES = 3 * 1024 * 1024


class PatchBuilderError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class FilePatch:
    path: str
    operation: ChangeOperation
    before_sha256: str | None
    after_sha256: str
    added_lines: int
    removed_lines: int
    diff: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class PatchSet:
    proposal_digest: str
    files: tuple[FilePatch, ...]

    @property
    def added_lines(self) -> int:
        return sum(item.added_lines for item in self.files)

    @property
    def removed_lines(self) -> int:
        return sum(item.removed_lines for item in self.files)

    @property
    def diff_text(self) -> str:
        return "".join(item.diff for item in self.files)

    @property
    def digest(self) -> str:
        payload = {
            "proposal_digest": self.proposal_digest,
            "files": [
                {
                    "path": item.path,
                    "before": item.before_sha256,
                    "after": item.after_sha256,
                    "diff_hash": hashlib.sha256(
                        item.diff.encode("utf-8")
                    ).hexdigest(),
                }
                for item in self.files
            ],
        }

        return hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode("utf-8")
        ).hexdigest()


def _split_lines(text: str) -> list[str]:
    parts = text.split("\n")

    if len(parts) > MAX_DIFF_LINES + 1:
        raise PatchBuilderError("Diff line limit exceeded")

    lines = [part + "\n" for part in parts[:-1]]

    if parts[-1]:
        lines.append(parts[-1])

    if len(lines) > MAX_DIFF_LINES:
        raise PatchBuilderError("Diff line limit exceeded")

    return lines


def _build_diff(path, before, after, operation):
    old_path = (
        "/dev/null"
        if operation == ChangeOperation.CREATE
        else f"a/{path}"
    )

    lines = list(difflib.unified_diff(
        _split_lines(before),
        _split_lines(after),
        fromfile=old_path,
        tofile=f"b/{path}",
        lineterm="\n",
    ))

    if not lines and operation == ChangeOperation.CREATE:
        return f"--- /dev/null\n+++ b/{path}\n", 0, 0

    added = 0
    removed = 0
    result = []

    for index, line in enumerate(lines):
        if index >= 2:
            if line.startswith("+"):
                added += 1
            elif line.startswith("-"):
                removed += 1

        result.append(line)

        if not line.endswith("\n"):
            result.append("\n\\ No newline at end of file\n")

    return "".join(result), added, removed


class PatchBuilder:
    def build(
        self,
        proposal: CodeChangeProposal,
        originals: dict[str, bytes | None],
    ) -> PatchSet:
        if not isinstance(proposal, CodeChangeProposal):
            raise PatchBuilderError("Invalid proposal")

        if not isinstance(originals, dict):
            raise PatchBuilderError("Invalid source snapshot")

        originals = dict(originals)

        expected = {item.path for item in proposal.changes}

        if set(originals) != expected:
            raise PatchBuilderError("Source snapshot mismatch")

        total_original_bytes = 0

        for original in originals.values():
            if original is not None:
                if not isinstance(original, bytes):
                    raise PatchBuilderError("Expected source bytes")

                if len(original) > MAX_FILE_BYTES:
                    raise PatchBuilderError("Original file too large")

                total_original_bytes += len(original)

        if total_original_bytes > MAX_PROPOSAL_BYTES:
            raise PatchBuilderError("Source snapshot too large")

        patches = []
        total_patch_bytes = 0

        for change in proposal.changes:
            original = originals[change.path]

            if change.operation == ChangeOperation.CREATE:
                if original is not None:
                    raise PatchBuilderError("Target already exists")

                before = ""
                before_hash = None

            else:
                if original is None:
                    raise PatchBuilderError("Original file missing")

                before_hash = hashlib.sha256(original).hexdigest()

                if before_hash != change.base_sha256:
                    raise PatchBuilderError("Original file has changed")

                try:
                    before = original.decode("utf-8")
                except UnicodeError:
                    raise PatchBuilderError("Invalid source encoding") from None

                if original == change.content.encode("utf-8"):
                    raise PatchBuilderError("Empty modification")

            diff, added, removed = _build_diff(
                change.path, before, change.content, change.operation
            )

            total_patch_bytes += len(diff.encode("utf-8"))

            if total_patch_bytes > MAX_PATCH_BYTES:
                raise PatchBuilderError("Patch size limit exceeded")

            patches.append(FilePatch(
                path=change.path,
                operation=change.operation,
                before_sha256=before_hash,
                after_sha256=change.content_sha256,
                added_lines=added,
                removed_lines=removed,
                diff=diff,
            ))

        return PatchSet(proposal.digest, tuple(patches))
