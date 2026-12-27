import hashlib

from dataclasses import FrozenInstanceError, replace

import pytest

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    CodeProposalError,
    ProposedFileChange,
    ChangeOperation as Operation,
    MAX_FILE_BYTES,
    MAX_FILES,
)


def create_change(path="jarvis/example.py", content="value = 42"):
    return ProposedFileChange(path, Operation.CREATE, content)


def test_create_file():
    change = create_change()

    assert change.operation == Operation.CREATE
    assert change.base_sha256 is None
    assert change.content_sha256 == hashlib.sha256(
        change.content.encode("utf-8")
    ).hexdigest()


def test_modify_file():
    change = ProposedFileChange(
        "jarvis/example.py",
        Operation.MODIFY,
        "value = 100",
        base_sha256="a" * 64,
    )

    assert change.base_sha256 == "a" * 64


def test_proposal_digest():
    proposal = CodeChangeProposal(
        "TASK-001", "New module", (create_change(),)
    )

    assert len(proposal.digest) == 64
    assert proposal.digest == replace(proposal).digest


def test_digest_binds_content_and_base():
    change = ProposedFileChange(
        "jarvis/example.py", Operation.MODIFY,
        "value = 1", "a" * 64,
    )
    proposal = CodeChangeProposal(
        "TASK-001", "Update module", (change,)
    )

    changed = replace(proposal, changes=(
        replace(change, content="value = 2"),
    ))
    stale = replace(proposal, changes=(
        replace(change, base_sha256="b" * 64),
    ))

    assert changed.digest != proposal.digest
    assert stale.digest != proposal.digest


def test_immutable_proposal():
    proposal = CodeChangeProposal(
        "TASK-001", "New module", (create_change(),)
    )

    with pytest.raises(FrozenInstanceError):
        proposal.task_id = "OTHER"


def test_content_not_exposed_in_repr():
    change = create_change(content="private-content-marker")

    assert "private-content-marker" not in repr(change)


@pytest.mark.parametrize("path", [
    "../outside.py",
    "/development_manager/a.py",
    "C:/development_manager/a.py",
    "development_manager/../jarvis/a.py",
    r"development_manager\main.py",
    "development_manager/.env",
    "development_manager/a.txt",
    "development_manager/storage/a.py",
    "development_manager//a.py",
    "jarvis/CON.py",
    "jarvis/LPT1.py",
    "jarvis/a.py:secret",
    "other/a.py",
    "jarvis/a.py.",
    "jarvis/../a.py",
    "development_manager/__pycache__/a.py",
])
def test_invalid_path(path):
    with pytest.raises(CodeProposalError):
        create_change(path=path)


@pytest.mark.parametrize("content", [
    None,
    b"value = 1",
    "\x00",
    "x" * (MAX_FILE_BYTES + 1),
    "\u0410" * (MAX_FILE_BYTES // 2 + 1),
    "\ud800",
])
def test_invalid_content(content):
    with pytest.raises(CodeProposalError):
        create_change(content=content)


def test_delete_not_allowed():
    with pytest.raises(CodeProposalError):
        ProposedFileChange(
            "jarvis/example.py", "delete", ""
        )


@pytest.mark.parametrize("operation,base_hash", [
    (Operation.CREATE, "a" * 64),
    (Operation.MODIFY, None),
    (Operation.MODIFY, "x" * 64),
    (Operation.MODIFY, "A" * 64),
])
def test_invalid_base_hash(operation, base_hash):
    with pytest.raises(CodeProposalError):
        ProposedFileChange(
            "jarvis/example.py",
            operation,
            "value = 1",
            base_hash,
        )


def test_duplicate_paths():
    with pytest.raises(CodeProposalError):
        CodeChangeProposal("TASK-001", "Duplicate", (
            create_change("jarvis/example.py"),
            create_change("jarvis/Example.py"),
        ))


def test_conflicting_paths():
    with pytest.raises(CodeProposalError):
        CodeChangeProposal("TASK-001", "Conflict", (
            create_change("jarvis/example.py"),
            create_change("jarvis/example.py/module.py"),
        ))


def test_file_count_limit():
    changes = tuple(
        create_change(f"jarvis/file_{i}.py")
        for i in range(MAX_FILES + 1)
    )

    with pytest.raises(CodeProposalError):
        CodeChangeProposal("TASK-001", "Too many files", changes)


def test_total_size_limit():
    changes = tuple(
        create_change(
            f"jarvis/file_{i}.py", "x" * MAX_FILE_BYTES
        )
        for i in range(5)
    )

    with pytest.raises(CodeProposalError):
        CodeChangeProposal("TASK-001", "Too large", changes)


def test_empty_proposal():
    with pytest.raises(CodeProposalError):
        CodeChangeProposal("TASK-001", "Empty", ())


@pytest.mark.parametrize("task_id,proposal_id", [
    ("", "PROPOSAL-001"),
    ("../task", "PROPOSAL-001"),
    ("TASK-001", "invalid proposal"),
])
def test_invalid_identity(task_id, proposal_id):
    with pytest.raises(CodeProposalError):
        CodeChangeProposal(
            task_id, "New module", (create_change(),),
            proposal_id=proposal_id,
        )


@pytest.mark.parametrize("summary", [None, "", "x" * 1001])
def test_invalid_summary(summary):
    with pytest.raises(CodeProposalError):
        CodeChangeProposal(
            "TASK-001", summary, (create_change(),)
        )
