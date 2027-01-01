import pytest

from dataclasses import replace

from development_manager.knowledge.root_cause_evidence import (
    RootCauseEvidence as Evidence,
    EvidenceKind as Kind,
)
from development_manager.tests.test_root_cause import hypothesis

CONTENT = b"Controlled reproduction report"

def context():
    item = hypothesis()
    evidence = Evidence.capture(item, Kind.CONTROLLED_TEST, CONTENT)
    item = replace(item, evidence_digests=(evidence.digest,))
    return item, evidence

def test_verified_content():
    item, evidence = context()
    assert evidence.verify(item, CONTENT)

def test_tampering():
    item, evidence = context()
    assert not evidence.verify(item, b"Modified report")

def test_foreign_hypothesis():
    _, evidence = context()
    assert not evidence.verify(hypothesis(), CONTENT)

def test_missing_binding():
    item, evidence = context()
    assert not evidence.verify(
        replace(item, evidence_digests=()), CONTENT
    )

def test_changed_kind():
    item, evidence = context()
    changed = replace(evidence, kind=Kind.DIAGNOSTIC)
    assert not changed.verify(item, CONTENT)

@pytest.mark.parametrize("content", [
    b"", "text", b"x" * (1024 * 1024 + 1),
])
def test_invalid_content(content):
    with pytest.raises(ValueError):
        Evidence.capture(hypothesis(), Kind.DIAGNOSTIC, content)
