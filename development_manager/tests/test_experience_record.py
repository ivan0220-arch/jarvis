import pytest

from dataclasses import replace, FrozenInstanceError
from datetime import datetime

from development_manager.knowledge.experience_record import (
    ExperienceRecord, ExperienceOutcome, ExperienceError,
)


def experience():
    return ExperienceRecord(
        error_id="a" * 32,
        correction_id="b" * 32,
        correction_digest="c" * 64,
        family_digest="d" * 64,
        exact_digest="e" * 64,
        validation_digest="f" * 64,
        owner_review_digest="1" * 64,
        outcome=ExperienceOutcome.APPROVED_CORRECTION,
    )


def test_valid_experience():
    item = experience()
    assert len(item.experience_id) == 32
    assert len(item.digest) == 64


def test_negative_experience():
    item = replace(
        experience(), outcome=ExperienceOutcome.FAILED_ATTEMPT
    )
    assert item.outcome is ExperienceOutcome.FAILED_ATTEMPT


def test_changed_digest():
    item = experience()
    changed = replace(item, validation_digest="2" * 64)
    assert changed.digest != item.digest


def test_immutable():
    item = experience()
    with pytest.raises(FrozenInstanceError):
        item.outcome = ExperienceOutcome.FAILED_ATTEMPT


@pytest.mark.parametrize("name,value", [
    ("error_id", "invalid"),
    ("correction_id", "invalid"),
    ("experience_id", "invalid"),
    ("correction_digest", "invalid"),
    ("family_digest", "invalid"),
    ("exact_digest", "invalid"),
    ("validation_digest", "invalid"),
    ("owner_review_digest", "invalid"),
    ("outcome", "approved_correction"),
    ("created_at", datetime(2026, 1, 1)),
])
def test_invalid_experience(name, value):
    with pytest.raises(ExperienceError):
        replace(experience(), **{name: value})
