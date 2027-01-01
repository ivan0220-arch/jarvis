import os
import shutil

from pathlib import Path

from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)


class TestWorkspaceError(RuntimeError):
    pass


class TestExecutionWorkspace:

    def materialize(self, snapshot, expected_digest, directory):
        if (
            type(snapshot) is not TestSourceSnapshot
            or snapshot.digest != expected_digest
        ):
            raise TestWorkspaceError("Source approval mismatch")

        root = Path(directory).absolute()

        if root.parent != root.parent.resolve(strict=True):
            raise TestWorkspaceError("Unsafe workspace parent")

        root.mkdir(exist_ok=False)

        try:
            for path, content in snapshot.files:
                target = root.joinpath(*path.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)

                with target.open("xb") as file:
                    file.write(content)

            self.verify(snapshot, root)

        except BaseException:
            shutil.rmtree(root)
            raise

        return root

    def verify(self, snapshot, directory):
        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid snapshot")

        root = Path(directory).absolute()

        if (
            not root.is_dir()
            or root.is_symlink()
            or root.is_junction()
        ):
            raise TestWorkspaceError("Unsafe workspace")

        expected = dict(snapshot.files)
        actual = set()

        def walk_error(error):
            raise error

        for directory, folders, files in os.walk(
            root, followlinks=False, onerror=walk_error
        ):
            current = Path(directory)

            for name in folders + files:
                item = current / name

                if item.is_symlink() or item.is_junction():
                    raise TestWorkspaceError("Linked workspace item")

            for name in files:
                item = current / name
                path = item.relative_to(root).as_posix()

                if path not in expected or not item.is_file():
                    raise TestWorkspaceError("Unexpected file")

                content = expected[path]

                with item.open("rb") as file:
                    if file.read(len(content) + 1) != content:
                        raise TestWorkspaceError("Source content mismatch")

                actual.add(path)

        if actual != set(expected):
            raise TestWorkspaceError("Missing source files")

        return True
