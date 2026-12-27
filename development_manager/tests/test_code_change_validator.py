import hashlib

from dataclasses import replace

import pytest

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ProposedFileChange,
    ChangeOperation,
)

from development_manager.execution.patch_builder import PatchBuilder

from development_manager.execution import code_change_validator as cv


PATH = "jarvis/example.py"


def prepare(source, original=None):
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
        task_id="TEST-VALIDATION",
        summary="Validate generated code",
        changes=(change,),
    )

    originals = {PATH: original}
    patch = PatchBuilder().build(proposal, originals)

    return proposal, originals, patch


@pytest.mark.parametrize("source", [
    "value = 42\n",
    "",
    "value = '\u041f\u0440\u0438\u0432\u0435\u0442'\n",
    "\ufeff# coding: utf-8\nvalue = 1\n",
    "def run():\r\n    return True\r\n",
])
def test_valid_source(source):
    args = prepare(source)
    result = cv.CodeChangeValidator().validate(*args)

    assert result.valid
    assert result.issues == ()
    assert result.proposal_digest == args[0].digest
    assert result.patch_digest == args[2].digest


def test_valid_modification():
    args = prepare("value = 2\n", b"value = 1\n")

    assert cv.CodeChangeValidator().validate(*args).valid


@pytest.mark.parametrize("source", [
    "# coding: latin-1\nvalue = 1\n",
    "# coding: cp1251\nvalue = 1\n",
    "# coding: unknown_encoding\nvalue = 1\n",
    "\ufeff# coding: latin-1\nvalue = 1\n",
])
def test_invalid_encoding(source):
    result = cv.CodeChangeValidator().validate(*prepare(source))

    assert not result.valid
    assert result.issues[0].code == "CV001"


@pytest.mark.parametrize("source", [
    "def broken(:\n",
    "value =\n",
    "return 1\n",
    "break\n",
    "continue\n",
    "nonlocal value\n",
    "def run(x, x):\n    pass\n",
    "from __future__ import unknown_feature\n",
])
def test_invalid_syntax(source):
    result = cv.CodeChangeValidator().validate(*prepare(source))

    assert not result.valid
    assert result.issues[0].code == "CV002"
    assert result.issues[0].path == PATH
    assert result.issues[0].line is not None


def test_ast_depth_limit():
    source = "value = " + "1+" * 150 + "1\n"

    result = cv.CodeChangeValidator().validate(*prepare(source))

    assert not result.valid
    assert result.issues[0].code == "CV003"


def test_ast_node_limit(monkeypatch):
    monkeypatch.setattr(cv, "MAX_AST_NODES", 10)

    source = "value = [1, 2, 3, 4, 5, 6, 7, 8, 9]\n"

    result = cv.CodeChangeValidator().validate(*prepare(source))

    assert not result.valid
    assert result.issues[0].code == "CV003"


def test_source_is_never_executed(tmp_path):
    target = tmp_path / "unexpected.txt"

    source = (
        f"open({str(target)!r}, 'w').write('unexpected')\n"
        "raise RuntimeError('Must never execute')\n"
    )

    result = cv.CodeChangeValidator().validate(*prepare(source))

    assert result.valid
    assert not target.exists()


@pytest.mark.parametrize("kind", [
    "proposal_digest",
    "diff",
    "after_hash",
    "line_count",
    "missing_files",
])
def test_tampered_patch(kind):
    proposal, originals, patch = prepare("value = 42\n")
    item = patch.files[0]

    if kind == "proposal_digest":
        patch = replace(patch, proposal_digest="0" * 64)

    elif kind == "diff":
        patch = replace(patch, files=(
            replace(item, diff=item.diff + "tampered"),
        ))

    elif kind == "after_hash":
        patch = replace(patch, files=(
            replace(item, after_sha256="0" * 64),
        ))

    elif kind == "line_count":
        patch = replace(patch, files=(
            replace(item, added_lines=999),
        ))

    else:
        patch = replace(patch, files=())

    result = cv.CodeChangeValidator().validate(
        proposal, originals, patch
    )

    assert not result.valid
    assert result.issues[0].code == "CV006"
    assert result.patch_digest is None


@pytest.mark.parametrize("originals", [
    {},
    {PATH: None},
    {PATH: b"value = 999\n"},
    {PATH: b"value = 1\n", "jarvis/extra.py": None},
])
def test_invalid_snapshot(originals):
    proposal, _, patch = prepare(
        "value = 2\n", b"value = 1\n"
    )

    result = cv.CodeChangeValidator().validate(
        proposal, originals, patch
    )

    assert not result.valid
    assert result.issues[0].code == "CV005"


def test_invalid_proposal():
    result = cv.CodeChangeValidator().validate(None, {}, None)

    assert not result.valid
    assert result.issues[0].code == "CV004"


def test_multiple_files_one_invalid():
    first = ProposedFileChange(
        path="jarvis/first.py",
        operation=ChangeOperation.CREATE,
        content="value = 1\n",
    )

    second = ProposedFileChange(
        path="jarvis/second.py",
        operation=ChangeOperation.CREATE,
        content="return 42\n",
    )

    proposal = CodeChangeProposal(
        task_id="TEST-MULTI",
        summary="Validate multiple files",
        changes=(first, second),
    )

    originals = {
        first.path: None,
        second.path: None,
    }

    patch = PatchBuilder().build(proposal, originals)

    result = cv.CodeChangeValidator().validate(
        proposal, originals, patch
    )

    assert not result.valid
    assert len(result.issues) == 1
    assert result.issues[0].path == second.path
    assert result.issues[0].code == "CV002"
