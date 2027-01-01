from __future__ import annotations

import hashlib
import json
import shutil

from dataclasses import dataclass, field
from pathlib import Path

from development_manager.execution.code_change_proposal import (
    validate_change_path,
)
from development_manager.execution.release_activation import (
    ResolvedActiveRelease,
)


class RuntimeImageError(RuntimeError):
    pass


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def file_hashes(files):
    return [
        (path, sha256(content))
        for path, content in sorted(files.items())
    ]


def digest_of(value):
    return sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )


@dataclass(frozen=True, slots=True)
class RuntimeImage:
    release_id: str
    generation: int
    baseline_digest: str
    files: tuple[tuple[str, bytes], ...] = field(repr=False)

    @property
    def digest(self):
        return digest_of({
            "release_id": self.release_id,
            "generation": self.generation,
            "baseline_digest": self.baseline_digest,
            "files": file_hashes(dict(self.files)),
        })


class RuntimeReleaseBuilder:
    REQUIRED_FILES = {
        "jarvis/gateway/api/server.py",
        "development_manager/core/application.py",
    }

    @staticmethod
    def _validate_path(path):
        if not isinstance(path, str):
            raise RuntimeImageError("Invalid path")

        if path == "development_manager/storage/__init__.py":
            return

        candidate = path

        if (
            path.startswith("jarvis/gateway/api/")
            and path.endswith((".html", ".css", ".js"))
        ):
            candidate = path.rsplit(".", 1)[0] + ".py"

        try:
            validate_change_path(candidate)
        except Exception:
            raise RuntimeImageError(f"Invalid runtime path: {path!r}") from None

    @classmethod
    def _validate_files(cls, files):
        if type(files) is not dict or not 1 <= len(files) <= 2000:
            raise RuntimeImageError("Invalid runtime files")

        names = {}
        total = 0

        for path, content in files.items():
            cls._validate_path(path)

            if type(content) is not bytes or len(content) > 1024 * 1024:
                raise RuntimeImageError("Invalid file content")

            total += len(content)

            parts = path.split("/")

            for index in range(1, len(parts) + 1):
                prefix = "/".join(parts[:index])
                key = prefix.casefold()

                if key in names and names[key] != prefix:
                    raise RuntimeImageError("Path collision")

                names[key] = prefix

                if index < len(parts) and prefix in files:
                    raise RuntimeImageError("Directory collision")

        if total > 32 * 1024 * 1024:
            raise RuntimeImageError("Runtime image too large")

    def build(self, baseline, resolved):
        self._validate_files(baseline)

        if type(resolved) is not ResolvedActiveRelease:
            raise RuntimeImageError("Invalid resolved release")

        snapshot = resolved.snapshot
        release = resolved.release

        if snapshot.active_release_id != release.manifest_sha256:
            raise RuntimeImageError("Release identity mismatch")

        updated = dict(baseline)
        seen = set()

        for item in release.files:
            try:
                validate_change_path(item.path)
            except Exception:
                raise RuntimeImageError("Invalid release path") from None

            if (
                item.path.casefold() in seen
                or type(item.content) is not bytes
                or sha256(item.content) != item.sha256
            ):
                raise RuntimeImageError("Invalid release file")

            seen.add(item.path.casefold())
            updated[item.path] = item.content

        self._validate_files(updated)

        if not self.REQUIRED_FILES.issubset(updated):
            raise RuntimeImageError("Missing runtime entrypoints")

        return RuntimeImage(
            release_id=release.manifest_sha256,
            generation=snapshot.generation,
            baseline_digest=digest_of(file_hashes(baseline)),
            files=tuple(sorted(updated.items())),
        )

    def materialize(self, image, expected_digest, directory):
        if type(image) is not RuntimeImage or image.digest != expected_digest:
            raise RuntimeImageError("Runtime image approval mismatch")

        files = dict(image.files)

        if len(files) != len(image.files):
            raise RuntimeImageError("Duplicate files")

        self._validate_files(files)

        if not self.REQUIRED_FILES.issubset(files):
            raise RuntimeImageError("Missing runtime entrypoints")

        root = Path(directory).absolute()
        root.mkdir(exist_ok=False)

        try:
            for path, content in files.items():
                target = root.joinpath(*path.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)

                with target.open("xb") as file:
                    file.write(content)

                if sha256(target.read_bytes()) != sha256(content):
                    raise RuntimeImageError("Written file mismatch")

        except BaseException:
            shutil.rmtree(root)
            raise

        return root
