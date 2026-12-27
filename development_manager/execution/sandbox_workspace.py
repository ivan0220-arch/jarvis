from __future__ import annotations

import hashlib
import os
import stat

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
)

from development_manager.execution.patch_builder import PatchSet

from development_manager.execution.code_security_review import (
    CodeSecurityReviewer,
    SecurityReviewState,
)


class SandboxWorkspaceError(RuntimeError):
    pass


def _is_link(info) -> bool:
    return (
        stat.S_ISLNK(info.st_mode)
        or bool(getattr(info, "st_file_attributes", 0) & 0x400)
    )


@dataclass(frozen=True, slots=True)
class StagedFile:
    path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class WorkspaceSnapshot:
    root: Path = field(repr=False)
    proposal_digest: str
    patch_digest: str
    security_state: SecurityReviewState
    files: tuple[StagedFile, ...]

    def verify(self) -> bool:
        expected = {
            item.path: item for item in self.files
        }

        directories = {""}

        for path in expected:
            parts = path.split("/")

            for index in range(1, len(parts)):
                directories.add("/".join(parts[:index]))

        seen_files = set()
        seen_dirs = {""}
        pending = [("", self.root)]

        try:
            while pending:
                prefix, directory = pending.pop()
                info = directory.lstat()

                if _is_link(info) or not stat.S_ISDIR(info.st_mode):
                    return False

                with os.scandir(directory) as entries:
                    for entry in entries:
                        name = (
                            f"{prefix}/{entry.name}"
                            if prefix else entry.name
                        )

                        info = Path(entry.path).lstat()

                        if _is_link(info):
                            return False

                        if stat.S_ISDIR(info.st_mode):
                            if name not in directories or name in seen_dirs:
                                return False

                            seen_dirs.add(name)
                            pending.append((name, Path(entry.path)))
                            continue

                        if not stat.S_ISREG(info.st_mode):
                            return False

                        item = expected.get(name)

                        if item is None or name in seen_files:
                            return False

                        if (
                            info.st_size != item.size_bytes
                            or info.st_nlink != 1
                        ):
                            return False

                        with open(entry.path, "rb") as stream:
                            data = stream.read(item.size_bytes + 1)

                        if hashlib.sha256(data).hexdigest() != item.sha256:
                            return False

                        seen_files.add(name)

            return (
                seen_files == set(expected)
                and seen_dirs == directories
            )

        except OSError:
            return False


class SandboxWorkspace:
    def __init__(self) -> None:
        self._reviewer = CodeSecurityReviewer()

    @contextmanager
    def stage(
        self,
        proposal: CodeChangeProposal,
        originals: dict[str, bytes | None],
        patch: PatchSet,
    ) -> Iterator[WorkspaceSnapshot]:

        report = self._reviewer.review(
            proposal, originals, patch
        )

        if report.state == SecurityReviewState.BLOCKED:
            raise SandboxWorkspaceError(
                "Proposal blocked by security review"
            )

        with TemporaryDirectory(prefix="jarvis-change-") as directory:
            root = Path(directory)
            files = []

            try:
                for change in proposal.changes:
                    data = change.content.encode("utf-8")
                    target = root.joinpath(*change.path.split("/"))

                    target.parent.mkdir(
                        parents=True, exist_ok=True
                    )

                    with target.open("xb") as stream:
                        stream.write(data)

                    files.append(StagedFile(
                        path=change.path,
                        sha256=change.content_sha256,
                        size_bytes=len(data),
                    ))

                snapshot = WorkspaceSnapshot(
                    root=root,
                    proposal_digest=report.validation.proposal_digest,
                    patch_digest=report.validation.patch_digest,
                    security_state=report.state,
                    files=tuple(files),
                )

                if not snapshot.verify():
                    raise SandboxWorkspaceError(
                        "Workspace integrity verification failed"
                    )

            except OSError:
                raise SandboxWorkspaceError(
                    "Workspace preparation failed"
                ) from None

            yield snapshot
