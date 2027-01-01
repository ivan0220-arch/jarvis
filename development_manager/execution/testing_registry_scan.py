import os
import hashlib
import json

from pathlib import Path

from development_manager.execution.testing_registry import (
    TestRegistry,
    TestRegistryError,
)


def scan_local_tests(root):
    root = Path(root).resolve(strict=True)
    files = {}
    total = 0

    def fail(error):
        raise error

    for relative in (
        "development_manager/tests",
        "jarvis/tests",
        "jarvis/gateway/api",
        "tests",
    ):
        directory = root / relative

        if not directory.exists():
            continue

        if directory.resolve() != directory:
            raise TestRegistryError("Invalid test directory")

        for folder, folders, names in os.walk(
            directory, followlinks=False, onerror=fail
        ):
            current = Path(folder)

            folders[:] = [
                name for name in folders
                if not name.startswith(".")
                and name != "__pycache__"
                and not (current / name).is_symlink()
                and not (current / name).is_junction()
            ]

            for name in sorted(names):
                if not (
                    name.startswith("test_") and name.endswith(".py")
                    or name.endswith("_test.py")
                ):
                    continue

                path = current / name

                if path.is_symlink() or path.is_junction():
                    continue

                if path.resolve(strict=True) != path or not path.is_file():
                    raise TestRegistryError("Invalid test file")

                with path.open("rb") as stream:
                    content = stream.read(TestRegistry.MAX_FILE_BYTES + 1)

                if len(content) > TestRegistry.MAX_FILE_BYTES:
                    raise TestRegistryError("Test file limit exceeded")

                total += len(content)

                if total > TestRegistry.MAX_TOTAL_BYTES:
                    raise TestRegistryError("Test source limit exceeded")

                if len(files) >= TestRegistry.MAX_FILES:
                    raise TestRegistryError("Test count limit exceeded")

                files[path.relative_to(root).as_posix()] = content

    manifest = [
        (path, hashlib.sha256(content).hexdigest())
        for path, content in sorted(files.items())
    ]

    snapshot_digest = hashlib.sha256(json.dumps(
        manifest, separators=(",", ":")
    ).encode()).hexdigest()

    return TestRegistry(snapshot_digest, files)
