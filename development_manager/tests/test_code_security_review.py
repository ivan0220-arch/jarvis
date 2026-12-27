import hashlib

from dataclasses import replace

import pytest

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ProposedFileChange,
    ChangeOperation,
)

from development_manager.execution.patch_builder import PatchBuilder

from development_manager.execution import code_security_review as sr


State = sr.SecurityReviewState
PATH = "jarvis/example.py"


def prepare(source, path=PATH, original=None, summary="Review code"):
    change = ProposedFileChange(
        path=path,
        content=source,
        operation=(
            ChangeOperation.CREATE
            if original is None
            else ChangeOperation.MODIFY
        ),
        base_sha256=(
            hashlib.sha256(original).hexdigest()
            if original is not None
            else None
        ),
    )

    proposal = CodeChangeProposal(
        task_id="TEST-SECURITY",
        summary=summary,
        changes=(change,),
    )

    originals = {path: original}
    patch = PatchBuilder().build(proposal, originals)

    return proposal, originals, patch


def review(source, **kwargs):
    return sr.CodeSecurityReviewer().review(
        *prepare(source, **kwargs)
    )


def test_safe_code():
    report = review("def add(a, b):\n    return a + b\n")

    assert report.state == State.NO_FINDINGS
    assert report.findings == ()
    assert report.requires_owner_approval


def test_invalid_python_blocked():
    assert review("return 42\n").state == State.BLOCKED


def test_tampered_patch_blocked():
    proposal, originals, patch = prepare("value = 1\n")
    patch = replace(patch, proposal_digest="0" * 64)

    report = sr.CodeSecurityReviewer().review(
        proposal, originals, patch
    )

    assert report.state == State.BLOCKED


def test_stale_source_blocked():
    proposal, _, patch = prepare("value = 2\n", original=b"value = 1\n")

    report = sr.CodeSecurityReviewer().review(
        proposal, {PATH: b"value = 3\n"}, patch
    )

    assert report.state == State.BLOCKED


@pytest.mark.parametrize("source", [
    "import os\n",
    "import subprocess as runner\n",
    "from pathlib import Path\n",
    "from os import system as run\n",
    "import httpx\n",
    "from importlib import import_module\n",
])
def test_sensitive_imports(source):
    report = review(source)

    assert report.state == State.REVIEW_REQUIRED
    assert any(item.code == "SR003" for item in report.findings)
    assert report.requires_owner_approval


@pytest.mark.parametrize("source", [
    "eval('1+1')\n",
    "exec('pass')\n",
    "compile('pass', 'test', 'exec')\n",
    "__import__('os')\n",
    "runner = eval\n",
    "obj.write_text('data')\n",
    "obj.__globals__\n",
    "obj.environ\n",
])
def test_sensitive_operations(source):
    report = review(source)

    assert report.state == State.REVIEW_REQUIRED
    assert any(item.code == "SR004" for item in report.findings)


@pytest.mark.parametrize("source", [
    "value = 'JARVIS_AUTH_DISABLED'\n",
    "value = 'DM_AUTO_APPROVE'\n",
    "value = 'OPENAI_API_KEY'\n",
])
def test_sensitive_configuration(source):
    report = review(source)

    assert report.state == State.REVIEW_REQUIRED
    assert any(item.code == "SR005" for item in report.findings)


@pytest.mark.parametrize("source", [
    "request(verify=False)\n",
    "run(shell=True)\n",
])
def test_risky_settings(source):
    report = review(source)

    assert report.state == State.REVIEW_REQUIRED
    assert any(item.code == "SR006" for item in report.findings)


@pytest.mark.parametrize("path", [
    "development_manager/security/new_rule.py",
    "development_manager/execution/code_security_review.py",
    "jarvis/gateway/api/auth.py",
])
def test_protected_components(path):
    report = review("value = 42\n", path=path)

    assert report.state == State.REVIEW_REQUIRED
    assert any(item.code == "SR002" for item in report.findings)


def test_embedded_secret_blocked():
    secret = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"
    report = review(f"value = {secret!r}\n")

    assert report.state == State.BLOCKED
    assert any(item.code == "SR001" for item in report.findings)
    assert secret not in repr(report)


def test_escaped_secret_blocked():
    source = "value = '\\x73\\x6b-abcdefghijklmnopqrstuvwxyz123456'\n"

    report = review(source)

    assert report.state == State.BLOCKED
    assert any(item.code == "SR001" for item in report.findings)


def test_summary_secret_blocked():
    secret = "jvs_" + "abcdefghijklmnopqrstuvwxyz123456"

    report = review("value = 1\n", summary=secret)

    assert report.state == State.BLOCKED
    assert secret not in repr(report)


def test_security_failure_blocks_changes(monkeypatch):
    def broken_mask(value):
        raise RuntimeError("Internal failure")

    monkeypatch.setattr(sr, "mask_secrets", broken_mask)

    report = review("value = 1\n")

    assert report.state == State.BLOCKED
    assert any(item.code == "SR007" for item in report.findings)


def test_duplicate_findings_are_grouped():
    report = review("eval('1')\neval('2')\neval('3')\n")

    findings = [
        item for item in report.findings
        if item.code == "SR004"
    ]

    assert len(findings) == 1
    assert findings[0].line == 1


def test_security_review_never_executes_code(tmp_path):
    target = tmp_path / "unexpected.txt"

    report = review(
        f"open({str(target)!r}, 'w').write('unexpected')\n"
    )

    assert report.state == State.REVIEW_REQUIRED
    assert not target.exists()
