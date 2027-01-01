import re

from dataclasses import dataclass, field

from development_manager.execution.runtime_release_builder import (
    digest_of,
    file_hashes,
)
from development_manager.execution.testing_scheduler import (
    TestSchedule,
)


class TestSourceError(ValueError):
    __test__ = False
    pass


@dataclass(frozen=True, slots=True, init=False)
class TestSourceSnapshot:
    files: tuple[tuple[str, bytes], ...] = field(repr=False)

    def __init__(self, files):
        if type(files) is not dict or not 1 <= len(files) <= 2000:
            raise TestSourceError("Invalid source files")

        names = {}
        total = 0

        for path, content in files.items():
            self._validate_path(path)

            if type(content) is not bytes or len(content) > 1024 * 1024:
                raise TestSourceError("Invalid file content")

            total += len(content)

            parts = path.split("/")

            for i in range(1, len(parts) + 1):
                prefix = "/".join(parts[:i])
                key = prefix.casefold()

                if key in names and names[key] != prefix:
                    raise TestSourceError("Path collision")

                names[key] = prefix

                if i < len(parts) and prefix in files:
                    raise TestSourceError("Directory collision")

        if total > 32 * 1024 * 1024:
            raise TestSourceError("Source size exceeded")

        object.__setattr__(self, "files", tuple(sorted(files.items())))

    @staticmethod
    def _validate_path(path):
        if type(path) is not str or len(path) > 240:
            raise TestSourceError("Invalid path")

        if path == "pyproject.toml":
            return

        parts = path.split("/")

        if (
            len(parts) < 2
            or parts[0] not in {"jarvis", "development_manager", "tests"}
            or not path.endswith((".py", ".html", ".css", ".js"))
        ):
            raise TestSourceError("Unsupported source path")

        for part in parts:
            if (
                not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
                or part.endswith(".")
                or part.casefold() in {"data", "logs", "__pycache__"}
                or re.fullmatch(
                    r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]",
                    part.split(".")[0],
                    re.IGNORECASE,
                )
            ):
                raise TestSourceError("Unsafe source path")

    @property
    def digest(self):
        return digest_of({
            "version": 1,
            "files": file_hashes(dict(self.files)),
        })

    def bind(self, schedule):
        if type(schedule) is not TestSchedule or not schedule.tasks:
            raise TestSourceError("Invalid schedule")

        hashes = dict(file_hashes(dict(self.files)))

        for task in schedule.tasks:
            if hashes.get(task.path) != task.sha256:
                raise TestSourceError("Test source mismatch")

        return digest_of({
            "version": 1,
            "schedule_digest": schedule.digest,
            "source_digest": self.digest,
        })
