import hashlib
import os
import re
import shutil
import subprocess

from pathlib import Path

from development_manager.execution.code_change_proposal import (
    validate_change_path,
)


class GitBaselineError(RuntimeError):
    pass


class GitBaselineProvider:
    MAX_FILES = 1200
    MAX_FILE_BYTES = 512 * 1024
    MAX_SOURCE_BYTES = 5 * 1024 * 1024

    def __init__(
        self, repo_path, approved_revision, approved_paths,
        *, git_executable=None
    ):
        self._root = Path(repo_path).resolve(strict=True)

        if not (self._root / ".git").exists():
            raise GitBaselineError("Invalid repository")

        if not isinstance(approved_revision, str) or not re.fullmatch(
            r"(?:[a-f0-9]{40}|[a-f0-9]{64})", approved_revision
        ):
            raise GitBaselineError("Invalid revision")

        if (
            type(approved_paths) is not tuple
            or not 1 <= len(approved_paths) <= self.MAX_FILES
        ):
            raise GitBaselineError("Invalid approved paths")

        for path in approved_paths:
            validate_change_path(path)

        if len({p.casefold() for p in approved_paths}) != len(approved_paths):
            raise GitBaselineError("Duplicate paths")

        executable = git_executable or shutil.which("git")

        if not executable:
            raise GitBaselineError("Git unavailable")

        self._git_path = Path(executable).resolve(strict=True)

        if self._root in self._git_path.parents:
            raise GitBaselineError("Untrusted Git executable")

        self._revision = approved_revision
        self._paths = approved_paths

    def _git(self, *args, data=b""):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith("GIT_")
        }

        env.update({
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_NO_REPLACE_OBJECTS": "1",
        })

        try:
            result = subprocess.run(
                [
                    str(self._git_path),
                    "--no-replace-objects",
                    "-C", str(self._root),
                    *args,
                ],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
                cwd=self._git_path.parent,
                timeout=30,
                check=True,
            )

        except (OSError, subprocess.SubprocessError):
            raise GitBaselineError("Baseline read failed") from None

        return result.stdout

    def read(self, revision):
        if revision != self._revision:
            raise GitBaselineError("Revision not approved")

        resolved = self._git(
            "rev-parse", "--verify", revision + "^{commit}"
        ).strip().decode("ascii")

        if resolved != revision:
            raise GitBaselineError("Commit mismatch")

        entries = self._git(
            "ls-tree", "-r", "-l", "-z", "--full-tree",
            revision, "--", "jarvis", "development_manager",
        )

        wanted = {p.encode("utf-8"): p for p in self._paths}
        objects = {}

        for line in entries.split(b"\0"):
            if not line:
                continue

            header, raw_path = line.split(b"\t", 1)

            if raw_path not in wanted:
                continue

            mode, kind, oid, size = header.split()

            if mode not in (b"100644", b"100755") or kind != b"blob":
                raise GitBaselineError("Unsupported Git object")

            length = int(size)

            if not 0 <= length <= self.MAX_FILE_BYTES:
                raise GitBaselineError("File size exceeded")

            objects[wanted[raw_path]] = (oid, length)

        if set(objects) != set(self._paths):
            raise GitBaselineError("Missing approved files")

        if sum(size for _, size in objects.values()) > self.MAX_SOURCE_BYTES:
            raise GitBaselineError("Source size exceeded")

        raw = self._git(
            "cat-file", "--batch",
            data=b"".join(
                objects[path][0] + b"\n"
                for path in self._paths
            ),
        )

        result = {}
        pos = 0

        for path in self._paths:
            oid, size = objects[path]
            end = raw.find(b"\n", pos)

            if end < 0:
                raise GitBaselineError("Invalid blob header")

            if raw[pos:end].split() != [
                oid, b"blob", str(size).encode("ascii")
            ]:
                raise GitBaselineError("Blob header mismatch")

            start = end + 1
            content = raw[start:start + size]

            if len(content) != size or raw[start + size:start + size + 1] != b"\n":
                raise GitBaselineError("Incomplete blob")

            algorithm = "sha1" if len(oid) == 40 else "sha256"

            actual = hashlib.new(
                algorithm,
                b"blob " + str(size).encode("ascii") + b"\0" + content,
            ).hexdigest().encode("ascii")

            if actual != oid:
                raise GitBaselineError("Blob hash mismatch")

            result[path] = content
            pos = start + size + 1

        if pos != len(raw):
            raise GitBaselineError("Unexpected blob data")

        return result
