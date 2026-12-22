from __future__ import annotations

from pathlib import Path


_DENIED_NAMES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".ssh",
    ".aws",
    ".gnupg",
    ".netrc",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
    "logs",
}

_DENIED_SUFFIXES = (
    ".sqlite3",
    ".sqlite",
    ".db",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".sqlite-wal",
    ".sqlite-shm",
    ".db-wal",
    ".db-shm",
    ".pem",
    ".key",
    ".pfx",
    ".p12",
    ".kdbx",
    ".log",
)


class FileAccessPolicy:
    """Restrict automated file access to a trusted workspace."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve(strict=True)

        if not self.root.is_dir():
            raise ValueError("Workspace root must be a directory")

    def _check_relative_path(self, path: Path) -> None:
        try:
            relative = path.relative_to(self.root)
        except ValueError:
            raise PermissionError(
                "Path is outside the allowed workspace"
            ) from None

        for part in relative.parts:
            normalized = part.casefold()

            if (
                part == ".."
                or ":" in part
                or part.rstrip(" .") != part
                or Path(part).is_reserved()
            ):
                raise PermissionError("Unsafe path component")

            if (
                normalized in _DENIED_NAMES
                or normalized == ".env"
                or normalized.startswith(".env.")
                or normalized.endswith(_DENIED_SUFFIXES)
                or ".log." in normalized
            ):
                raise PermissionError("Sensitive path is not allowed")

    def resolve_read_path(self, path: str | Path) -> Path:
        if not isinstance(path, (str, Path)):
            raise ValueError("Path must be a string or Path")

        if not str(path).strip():
            raise ValueError("Path cannot be empty")

        candidate = Path(path)

        if (
            not candidate.is_absolute()
            and (candidate.drive or candidate.root)
        ):
            raise PermissionError("Ambiguous absolute path")

        if not candidate.is_absolute():
            candidate = self.root / candidate

        self._check_relative_path(candidate)

        resolved = candidate.resolve(strict=True)

        self._check_relative_path(resolved)

        if not resolved.is_file() and not resolved.is_dir():
            raise PermissionError("Unsupported filesystem object")

        return resolved
