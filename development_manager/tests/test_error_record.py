import pytest

from dataclasses import FrozenInstanceError, replace
from datetime import datetime

from development_manager.knowledge.error_record import (
    ErrorRecord, ErrorRecordError,
)


def record():
    return ErrorRecord(
        task_id="TASK-001",
        domain="software",
        component="runtime_supervisor",
        error_code="STARTUP_FAILED",
        summary="Runtime failed to start",
        expected="Running",
        observed="Stopped",
    )


def test_valid_record():
    item = record()
    assert len(item.error_id) == 32
    assert item.domain == "software"


def test_unique_identity():
    assert record().error_id != record().error_id


def test_immutable():
    item = record()
    with pytest.raises(FrozenInstanceError):
        item.summary = "Changed"


@pytest.mark.parametrize("name,value", [
    ("task_id", ""),
    ("domain", ""),
    ("component", "../runtime"),
    ("error_code", "invalid code"),
    ("summary", ""),
    ("summary", "x" * 2049),
    ("observed", "x" * 4097),
    ("expected", None),
    ("error_id", "invalid"),
    ("created_at", datetime(2026, 1, 1)),
])
def test_invalid_record(name, value):
    with pytest.raises(ErrorRecordError):
        replace(record(), **{name: value})


@pytest.mark.parametrize("domain", [
    "software", "cad", "fire_alarm", "cctv",
    "electrical", "mechanical",
])
def test_universal_domain(domain):
    assert replace(record(), domain=domain).domain == domain


def test_private_description():
    assert record().summary not in repr(record())
