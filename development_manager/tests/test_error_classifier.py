from dataclasses import replace

import pytest

from development_manager.knowledge.error_classifier import (
    ErrorClassifier as Classifier,
    ErrorCategory as Category,
)
from development_manager.tests.test_error_record import record


@pytest.mark.parametrize("domain,code,expected", [
    ("software", "SYNTAX_ERROR", Category.SYNTAX),
    ("software", "LOGIC_ERROR", Category.LOGIC),
    ("software", "STARTUP_FAILED", Category.INFRASTRUCTURE),
    ("software", "TIMEOUT", Category.INFRASTRUCTURE),
    ("software", "ACCESS_DENIED", Category.SECURITY),
    ("software", "INVALID_DATA", Category.DATA),
    ("cad", "DIMENSION_MISMATCH", Category.ENGINEERING),
    ("fire_alarm", "DESIGN_RULE_VIOLATION", Category.ENGINEERING),
    ("cctv", "CONNECTION_FAILED", Category.INFRASTRUCTURE),
    ("electrical", "CALCULATION_ERROR", Category.ENGINEERING),
    ("mechanical", "SPECIFICATION_MISMATCH", Category.ENGINEERING),
    ("unknown", "DIMENSION_MISMATCH", Category.UNKNOWN),
    ("software", "UNRECOGNIZED", Category.UNKNOWN),
    ("SOFTWARE", "syntax_error", Category.SYNTAX),
])
def test_classification(domain, code, expected):
    item = replace(record(), domain=domain, error_code=code)
    assert Classifier.classify(item) is expected


def test_description_does_not_override_code():
    item = replace(record(), summary="SYNTAX_ERROR")
    assert Classifier.classify(item) is Category.INFRASTRUCTURE


def test_invalid_record():
    with pytest.raises(TypeError):
        Classifier.classify(None)
