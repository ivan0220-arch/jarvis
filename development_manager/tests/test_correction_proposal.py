import pytest

from dataclasses import replace, FrozenInstanceError

from development_manager.knowledge.correction_proposal import (
    CorrectionProposal, CorrectionError,
)


def proposal():
    return CorrectionProposal(
        error_id="a" * 32,
        hypothesis_id="b" * 32,
        review_digest="c" * 64,
        baseline_digest="d" * 64,
        candidate_digest="e" * 64,
        description="Correct runtime configuration",
        expected_result="Runtime starts successfully",
    )


def test_valid_proposal():
    item = proposal()
    assert len(item.correction_id) == 32
    assert len(item.digest) == 64


def test_stable_digest():
    item = proposal()
    assert item.digest == replace(item).digest


def test_changed_candidate():
    item = proposal()
    changed = replace(item, candidate_digest="f" * 64)
    assert changed.digest != item.digest


def test_unique_identity():
    assert proposal().correction_id != proposal().correction_id


def test_immutable():
    item = proposal()
    with pytest.raises(FrozenInstanceError):
        item.description = "Changed"


@pytest.mark.parametrize("name,value", [
    ("error_id", "invalid"),
    ("hypothesis_id", "invalid"),
    ("correction_id", "invalid"),
    ("review_digest", "invalid"),
    ("baseline_digest", "invalid"),
    ("candidate_digest", "d" * 64),
    ("description", ""),
    ("expected_result", ""),
    ("description", "x" * 4097),
])
def test_invalid_proposal(name, value):
    with pytest.raises(CorrectionError):
        replace(proposal(), **{name: value})
