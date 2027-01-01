import pytest

from dataclasses import FrozenInstanceError, replace

from development_manager.knowledge.root_cause import (
    RootCauseHypothesis,
    RootCauseError,
)
from development_manager.tests.test_error_record import record


def hypothesis():
    return RootCauseHypothesis(
        error_id=record().error_id,
        explanation="Possible invalid runtime configuration",
    )


def test_valid_hypothesis():
    item = hypothesis()
    assert len(item.hypothesis_id) == 32
    assert item.evidence_digests == ()


def test_bind_evidence():
    item = replace(
        hypothesis(), evidence_digests=("a" * 64, "b" * 64)
    )
    assert len(item.evidence_digests) == 2


def test_immutable():
    item = hypothesis()
    with pytest.raises(FrozenInstanceError):
        item.explanation = "Changed"


@pytest.mark.parametrize("name,value", [
    ("error_id", "invalid"),
    ("hypothesis_id", "invalid"),
    ("explanation", ""),
    ("explanation", "x" * 4097),
    ("evidence_digests", ["a" * 64]),
    ("evidence_digests", ("invalid",)),
    ("evidence_digests", ("a" * 64, "a" * 64)),
    ("evidence_digests", tuple(f"{i:064x}" for i in range(33))),
])
def test_invalid_hypothesis(name, value):
    with pytest.raises(RootCauseError):
        replace(hypothesis(), **{name: value})
