import hashlib

from dataclasses import replace

import pytest

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ProposedFileChange,
    ChangeOperation as Operation,
    MAX_FILE_BYTES,
)
from development_manager.execution import patch_builder as pb


PATH = "jarvis/example.py"


def create_change(content="value = 42\n", path=PATH):
    return ProposedFileChange(path, Operation.CREATE, content)


def modify_change(before, after, path=PATH):
    return ProposedFileChange(
        path, Operation.MODIFY, after,
        hashlib.sha256(before).hexdigest(),
    )


def proposal(*changes):
    return CodeChangeProposal("TASK-001", "Update code", changes)


def test_modify_diff():
    before = b"value = 1\n"
    change = modify_change(before, "value = 2\n")

    result = pb.PatchBuilder().build(
        proposal(change), {PATH: before}
    )

    assert result.added_lines == 1
    assert result.removed_lines == 1
    assert "-value = 1" in result.diff_text
    assert "+value = 2" in result.diff_text
    assert result.files[0].before_sha256 == change.base_sha256


def test_create_diff():
    result = pb.PatchBuilder().build(
        proposal(create_change()), {PATH: None}
    )

    assert result.added_lines == 1
    assert result.removed_lines == 0
    assert "--- /dev/null" in result.diff_text


def test_empty_new_file():
    result = pb.PatchBuilder().build(
        proposal(create_change("")), {PATH: None}
    )

    assert result.added_lines == 0
    assert "--- /dev/null" in result.diff_text


def test_no_final_newline():
    before = b"value = 1"
    result = pb.PatchBuilder().build(
        proposal(modify_change(before, "value = 2")),
        {PATH: before},
    )

    assert result.diff_text.count(
        r"\ No newline at end of file"
    ) == 2


def test_crlf_source():
    before = b"value = 1\r\n"

    result = pb.PatchBuilder().build(
        proposal(modify_change(before, "value = 2\r\n")),
        {PATH: before},
    )

    assert "-value = 1\r\n" in result.diff_text
    assert "+value = 2\r\n" in result.diff_text


def test_multiple_files():
    before = b"x = 1\n"
    second = "jarvis/second.py"

    result = pb.PatchBuilder().build(
        proposal(
            modify_change(before, "x = 2\n"),
            create_change("a = 1\nb = 2\n", second),
        ),
        {PATH: before, second: None},
    )

    assert len(result.files) == 2
    assert result.added_lines == 3
    assert result.removed_lines == 1


def test_patch_digest():
    change = create_change()
    original = proposal(change)
    builder = pb.PatchBuilder()

    first = builder.build(original, {PATH: None})
    second = builder.build(original, {PATH: None})

    updated = replace(original, changes=(
        replace(change, content="value = 100\n"),
    ))

    third = builder.build(updated, {PATH: None})

    assert first.digest == second.digest
    assert first.digest != third.digest


def test_repr_hides_content():
    result = pb.PatchBuilder().build(
        proposal(create_change("private-source-marker")),
        {PATH: None},
    )

    assert "private-source-marker" not in repr(result)


@pytest.mark.parametrize("snapshot", [
    {},
    {PATH: None, "jarvis/other.py": None},
])
def test_snapshot_mismatch(snapshot):
    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(create_change()), snapshot
        )


def test_create_existing_file():
    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(create_change()), {PATH: b""}
        )


def test_missing_original():
    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(modify_change(b"old", "new")),
            {PATH: None},
        )


def test_stale_original():
    with pytest.raises(pb.PatchBuilderError, match="has changed"):
        pb.PatchBuilder().build(
            proposal(modify_change(b"old", "new")),
            {PATH: b"changed externally"},
        )


def test_invalid_source_type():
    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(create_change()), {PATH: "not bytes"}
        )


def test_unchanged_file():
    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(modify_change(b"value = 1", "value = 1")),
            {PATH: b"value = 1"},
        )


def test_invalid_encoding():
    before = b"\xff"

    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(modify_change(before, "value = 2")),
            {PATH: before},
        )


def test_oversized_original():
    before = b"x" * (MAX_FILE_BYTES + 1)

    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(modify_change(before, "value = 2")),
            {PATH: before},
        )


def test_original_snapshot_limit():
    before = b"x" * MAX_FILE_BYTES

    changes = tuple(
        modify_change(
            before, "value = 1", f"jarvis/file_{i}.py"
        )
        for i in range(5)
    )

    originals = {item.path: before for item in changes}

    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(proposal(*changes), originals)


def test_generated_line_limit():
    content = "x\n" * (pb.MAX_DIFF_LINES + 1)

    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(create_change(content)), {PATH: None}
        )


def test_original_line_limit():
    before = b"x\n" * (pb.MAX_DIFF_LINES + 1)

    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(modify_change(before, "value = 1")),
            {PATH: before},
        )


def test_patch_size_limit(monkeypatch):
    monkeypatch.setattr(pb, "MAX_PATCH_BYTES", 10)

    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(create_change()), {PATH: None}
        )


def test_no_file_modification(tmp_path):
    path = tmp_path / "example.py"
    path.write_bytes(b"value = 1\n")

    before = path.read_bytes()

    pb.PatchBuilder().build(
        proposal(modify_change(before, "value = 2\n")),
        {PATH: before},
    )

    assert path.read_bytes() == before


def test_invalid_proposal():
    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(None, {})


@pytest.mark.parametrize("snapshot", [None, []])
def test_invalid_snapshot_type(snapshot):
    with pytest.raises(pb.PatchBuilderError):
        pb.PatchBuilder().build(
            proposal(create_change()), snapshot
        )
