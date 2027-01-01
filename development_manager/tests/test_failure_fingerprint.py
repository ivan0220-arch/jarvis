import re
import pytest

from dataclasses import replace
from datetime import timedelta

from development_manager.knowledge.failure_fingerprint import (
    FailureFingerprint as Fingerprint,
)
from development_manager.tests.test_error_record import record


def test_digest_format():
    signature = Fingerprint.build(record())
    assert re.fullmatch(r"[a-f0-9]{64}", signature.family_digest)
    assert re.fullmatch(r"[a-f0-9]{64}", signature.exact_digest)


def test_same_error_different_task():
    first = record()
    second = replace(
        record(),
        task_id="TASK-999",
        created_at=first.created_at + timedelta(days=1),
    )
    assert Fingerprint.build(first) == Fingerprint.build(second)


@pytest.mark.parametrize("name,value", [
    ("domain", "cad"),
    ("component", "another_component"),
    ("error_code", "DIFFERENT_ERROR"),
])
def test_different_family(name, value):
    first = record()
    second = replace(first, **{name: value})
    assert Fingerprint.build(first) != Fingerprint.build(second)
    assert Fingerprint.build(first).family_digest != (
        Fingerprint.build(second).family_digest
    )


@pytest.mark.parametrize("name,value", [
    ("summary", "Different description"),
    ("expected", "Different expectation"),
    ("observed", "Different result"),
])
def test_same_family_different_details(name, value):
    first = Fingerprint.build(record())
    second = Fingerprint.build(replace(record(), **{name: value}))
    assert first.family_digest == second.family_digest
    assert first.exact_digest != second.exact_digest


def test_normalized_labels():
    first = record()
    second = replace(
        first, domain="SOFTWARE", error_code="startup_failed"
    )
    assert Fingerprint.build(first) == Fingerprint.build(second)


def test_invalid_record():
    with pytest.raises(TypeError):
        Fingerprint.build(None)
