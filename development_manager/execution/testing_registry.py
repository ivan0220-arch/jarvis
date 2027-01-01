import ast
import hashlib
import json
import re

from dataclasses import dataclass, asdict

from development_manager.execution.sandbox_diagnostics import trusted_test_ids


class TestRegistryError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TestFileRecord:
    path: str
    sha256: str
    test_ids: tuple[str, ...]


class TestRegistry:
    MAX_FILES = 1500
    MAX_FILE_BYTES = 512 * 1024
    MAX_TOTAL_BYTES = 16 * 1024 * 1024

    @staticmethod
    def _validate_path(path):
        if type(path) is not str or len(path) > 240:
            raise TestRegistryError("Invalid test path")

        parts = path.split("/")

        if (
            len(parts) < 2
            or parts[0] not in ("jarvis", "development_manager", "tests")
            or any(
                not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
                or part.endswith(".")
                for part in parts
            )
            or not (
                parts[-1].startswith("test_") and path.endswith(".py")
                or parts[-1].endswith("_test.py")
            )
        ):
            raise TestRegistryError("Invalid test path")

    def __init__(self, revision, test_files):
        if type(revision) is not str or not re.fullmatch(
            r"(?:[a-f0-9]{40}|[a-f0-9]{64})", revision
        ):
            raise TestRegistryError("Invalid revision")

        if type(test_files) is not dict or not 1 <= len(test_files) <= self.MAX_FILES:
            raise TestRegistryError("Invalid test collection")

        records = []
        seen = set()
        total = 0

        for path, content in test_files.items():
            self._validate_path(path)

            if path.casefold() in seen:
                raise TestRegistryError("Duplicate test path")

            seen.add(path.casefold())

            if type(content) is not bytes or len(content) > self.MAX_FILE_BYTES:
                raise TestRegistryError("Invalid test content")

            total += len(content)

            if total > self.MAX_TOTAL_BYTES:
                raise TestRegistryError("Test source limit exceeded")

            try:
                ast.parse(content, filename=path)
                ids = trusted_test_ids({path: content}, (path,))
            except (ValueError, SyntaxError, RecursionError):
                raise TestRegistryError("Invalid test source") from None

            records.append(TestFileRecord(
                path,
                hashlib.sha256(content).hexdigest(),
                tuple(sorted(ids)),
            ))

        self._revision = revision
        self._records = tuple(sorted(records, key=lambda item: item.path))

        manifest = {
            "version": 1,
            "revision": revision,
            "files": [asdict(item) for item in self._records],
        }

        self._digest = hashlib.sha256(json.dumps(
            manifest, sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()

    @property
    def revision(self):
        return self._revision

    @property
    def digest(self):
        return self._digest

    @property
    def records(self):
        return self._records

    @property
    def definition_count(self):
        return sum(len(item.test_ids) for item in self._records)

    def get(self, path):
        return next(
            (item for item in self._records if item.path == path),
            None,
        )
