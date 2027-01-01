import pytest

from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.execution.testing_execution_workspace import (
    TestExecutionWorkspace as Workspace,
    TestWorkspaceError as WorkspaceError,
)


@pytest.fixture
def env(tmp_path):
    snapshot = Snapshot({
        "jarvis/example.py": b"value = 42\n",
        "tests/test_example.py": b"def test_ok():\n    assert True\n",
    })

    return Workspace(), snapshot, tmp_path / "source"


def test_materialize(env):
    workspace, snapshot, root = env

    result = workspace.materialize(
        snapshot, snapshot.digest, root
    )

    assert result == root
    assert workspace.verify(snapshot, root)

    for path, content in snapshot.files:
        assert (root / path).read_bytes() == content


def test_wrong_digest(env):
    workspace, snapshot, root = env

    with pytest.raises(WorkspaceError):
        workspace.materialize(snapshot, "0" * 64, root)

    assert not root.exists()


def test_existing_directory(env):
    workspace, snapshot, root = env
    root.mkdir()

    marker = root / "existing.txt"
    marker.write_bytes(b"preserve")

    with pytest.raises(FileExistsError):
        workspace.materialize(snapshot, snapshot.digest, root)

    assert marker.read_bytes() == b"preserve"


def test_changed_file(env):
    workspace, snapshot, root = env
    workspace.materialize(snapshot, snapshot.digest, root)

    (root / "jarvis/example.py").write_bytes(b"value = 99")

    with pytest.raises(WorkspaceError):
        workspace.verify(snapshot, root)


def test_missing_file(env):
    workspace, snapshot, root = env
    workspace.materialize(snapshot, snapshot.digest, root)

    (root / "jarvis/example.py").unlink()

    with pytest.raises(WorkspaceError):
        workspace.verify(snapshot, root)


def test_unexpected_file(env):
    workspace, snapshot, root = env
    workspace.materialize(snapshot, snapshot.digest, root)

    (root / "conftest.py").write_bytes(b"# unexpected")

    with pytest.raises(WorkspaceError):
        workspace.verify(snapshot, root)


def test_cleanup_after_error(env, monkeypatch):
    workspace, snapshot, root = env

    def fail(*args):
        raise WorkspaceError("Verification failed")

    monkeypatch.setattr(workspace, "verify", fail)

    with pytest.raises(WorkspaceError):
        workspace.materialize(snapshot, snapshot.digest, root)

    assert not root.exists()
