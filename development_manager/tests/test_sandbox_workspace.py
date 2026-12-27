import hashlib
import stat

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ProposedFileChange,
    ChangeOperation,
)

from development_manager.execution.patch_builder import PatchBuilder

from development_manager.execution.sandbox_workspace import (
    SandboxWorkspace,
    SandboxWorkspaceError,
)

from development_manager.execution.code_security_review import (
    SecurityReviewState,
)


PATH = "jarvis/example.py"


def prepare(source="value = 42\n", original=None):
    change = ProposedFileChange(
        path=PATH,
        operation=(
            ChangeOperation.CREATE
            if original is None
            else ChangeOperation.MODIFY
        ),
        content=source,
        base_sha256=(
            hashlib.sha256(original).hexdigest()
            if original is not None
            else None
        ),
    )

    proposal = CodeChangeProposal(
        task_id="TEST-SANDBOX",
        summary="Workspace test",
        changes=(change,),
    )

    originals = {PATH: original}
    patch = PatchBuilder().build(proposal, originals)

    return proposal, originals, patch


def test_create_workspace():
    args = prepare("value = '\u041f\u0440\u0438\u0432\u0435\u0442'\n")

    with SandboxWorkspace().stage(*args) as workspace:
        data = (workspace.root / PATH).read_bytes()

        assert data == args[0].changes[0].content.encode("utf-8")
        assert workspace.verify()
        assert workspace.proposal_digest == args[0].digest
        assert workspace.patch_digest == args[2].digest
        assert workspace.files[0].sha256 == hashlib.sha256(data).hexdigest()


def test_cleanup_after_exit():
    with SandboxWorkspace().stage(*prepare()) as workspace:
        root = workspace.root
        assert root.exists()

    assert not root.exists()
    assert not workspace.verify()


def test_cleanup_after_exception():
    with pytest.raises(RuntimeError, match="consumer failure"):
        with SandboxWorkspace().stage(*prepare()) as workspace:
            root = workspace.root
            raise RuntimeError("consumer failure")

    assert not root.exists()


def test_original_project_not_modified(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    original = tmp_path / PATH
    original.parent.mkdir()
    original.write_bytes(b"value = 1\n")

    args = prepare("value = 2\n", original.read_bytes())

    with SandboxWorkspace().stage(*args) as workspace:
        assert original.read_bytes() == b"value = 1\n"
        assert (workspace.root / PATH).read_bytes() == b"value = 2\n"

    assert original.read_bytes() == b"value = 1\n"


def test_empty_file():
    with SandboxWorkspace().stage(*prepare("")) as workspace:
        assert (workspace.root / PATH).read_bytes() == b""
        assert workspace.verify()


def test_multiple_files():
    proposal, originals, _ = prepare()

    second = ProposedFileChange(
        path="development_manager/example.py",
        operation=ChangeOperation.CREATE,
        content="value = 2\n",
    )

    proposal = replace(
        proposal,
        changes=(*proposal.changes, second),
    )

    originals[second.path] = None
    patch = PatchBuilder().build(proposal, originals)

    with SandboxWorkspace().stage(
        proposal, originals, patch
    ) as workspace:
        assert len(workspace.files) == 2
        assert workspace.verify()


def test_code_not_executed(tmp_path):
    target = tmp_path / "unexpected.txt"
    source = f"open({str(target)!r}, 'w').write('unexpected')\n"

    with SandboxWorkspace().stage(*prepare(source)) as workspace:
        assert workspace.verify()
        assert not target.exists()


def test_sensitive_code_can_be_staged():
    with SandboxWorkspace().stage(
        *prepare("import os\n")
    ) as workspace:
        assert workspace.security_state == SecurityReviewState.REVIEW_REQUIRED
        assert workspace.verify()


def test_invalid_code_blocked():
    with pytest.raises(SandboxWorkspaceError):
        with SandboxWorkspace().stage(*prepare("return 1\n")):
            pytest.fail("Invalid code was staged")


def test_secret_blocked():
    secret = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"

    with pytest.raises(SandboxWorkspaceError):
        with SandboxWorkspace().stage(*prepare(f"value = {secret!r}\n")):
            pytest.fail("Secret was staged")


def test_stale_original_blocked():
    proposal, _, patch = prepare("value = 2\n", b"value = 1\n")

    with pytest.raises(SandboxWorkspaceError):
        with SandboxWorkspace().stage(
            proposal, {PATH: b"value = 3\n"}, patch
        ):
            pytest.fail("Stale proposal was staged")


def test_tampered_patch_blocked():
    proposal, originals, patch = prepare()

    patch = replace(patch, proposal_digest="0" * 64)

    with pytest.raises(SandboxWorkspaceError):
        with SandboxWorkspace().stage(
            proposal, originals, patch
        ):
            pytest.fail("Tampered patch was staged")


@pytest.mark.parametrize("kind", [
    "missing",
    "changed",
    "extra_file",
    "extra_dir",
    "rename",
])
def test_workspace_tampering(kind):
    with SandboxWorkspace().stage(*prepare()) as workspace:
        target = workspace.root / PATH

        if kind == "missing":
            target.unlink()

        elif kind == "changed":
            target.write_bytes(b"value = 99\n")

        elif kind == "extra_file":
            (workspace.root / "extra.py").write_bytes(b"pass")

        elif kind == "extra_dir":
            (workspace.root / "unexpected").mkdir()

        else:
            target.rename(target.with_name("renamed.py"))

        assert not workspace.verify()


@pytest.mark.parametrize("kind", [
    "symlink",
    "reparse",
    "hardlink",
])
def test_unsafe_filesystem_entries(monkeypatch, kind):
    with SandboxWorkspace().stage(*prepare()) as workspace:
        target = workspace.root / PATH
        original_lstat = Path.lstat

        def fake_lstat(path):
            info = original_lstat(path)

            if path != target:
                return info

            return SimpleNamespace(
                st_mode=(
                    stat.S_IFLNK
                    if kind == "symlink"
                    else info.st_mode
                ),
                st_file_attributes=(
                    0x400 if kind == "reparse" else 0
                ),
                st_size=info.st_size,
                st_nlink=2 if kind == "hardlink" else 1,
            )

        with monkeypatch.context() as context:
            context.setattr(Path, "lstat", fake_lstat)
            assert not workspace.verify()


def test_independent_workspaces():
    args = prepare()

    with SandboxWorkspace().stage(*args) as first:
        with SandboxWorkspace().stage(*args) as second:
            assert first.root != second.root
            assert first.verify()
            assert second.verify()


def test_write_failure_cleanup(monkeypatch):
    original_open = Path.open
    roots = []

    def broken_open(path, mode="r", *args, **kwargs):
        if mode == "xb":
            roots.append(path.parents[1])
            raise OSError("Write failure")

        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", broken_open)

    with pytest.raises(SandboxWorkspaceError):
        with SandboxWorkspace().stage(*prepare()):
            pytest.fail("Workspace creation should fail")

    assert roots
    assert all(not root.exists() for root in roots)
